"""Build multi-run × multi-metric comparison tables for reports."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from patrol.campaign import Objective
from patrol.explore import baseline_run, metric_worse
from patrol.state import CampaignState, RunRecord
from patrol.timefmt import format_cst

# Prefer these extra keys when present in metrics.jsonl
COMMON_METRIC_KEYS = (
    "train_loss",
    "val_loss",
    "val_acc",
    "val_mse",
    "eval_return",
    "score",
    "accuracy",
    "loss",
)


def _read_metric_extrema(run_dir: str | None, keys: list[str], *, higher_is_better: dict[str, bool]) -> dict[str, dict[str, float | None]]:
    """Return {key: {best, final}} from metrics.jsonl for requested keys."""
    out: dict[str, dict[str, float | None]] = {k: {"best": None, "final": None} for k in keys}
    if not run_dir:
        return out
    path = Path(run_dir) / "metrics.jsonl"
    if not path.exists():
        candidates = list(Path(run_dir).rglob("metrics.jsonl"))
        path = candidates[0] if candidates else path
    if not path.exists():
        return out
    try:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(row, dict):
                    continue
                for k in keys:
                    val = row.get(k)
                    if not isinstance(val, (int, float)):
                        continue
                    fval = float(val)
                    out[k]["final"] = fval
                    prev = out[k]["best"]
                    if prev is None:
                        out[k]["best"] = fval
                    elif higher_is_better.get(k, True):
                        out[k]["best"] = max(prev, fval)
                    else:
                        out[k]["best"] = min(prev, fval)
    except OSError:
        pass
    return out


def _overrides_summary(rec: RunRecord, max_len: int = 60) -> str:
    ov = (rec.launch or {}).get("overrides") or []
    if not ov:
        return "-"
    text = ", ".join(str(x) for x in ov)
    if len(text) > max_len:
        return text[: max_len - 1] + "…"
    return text


def collect_compare_keys(state: CampaignState, objective: Objective) -> list[str]:
    primary = objective.primary_metric
    keys = [primary]
    # Scan a few runs for common keys
    seen: set[str] = set()
    for rec in list(state.runs.values())[:12]:
        if not rec.run_dir:
            continue
        path = Path(rec.run_dir) / "metrics.jsonl"
        if not path.exists():
            continue
        try:
            with path.open(encoding="utf-8") as fh:
                for _ in range(5):
                    line = fh.readline()
                    if not line:
                        break
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(row, dict):
                        seen.update(str(k) for k in row.keys() if k != "step")
        except OSError:
            continue
    for k in COMMON_METRIC_KEYS:
        if k in seen and k not in keys:
            keys.append(k)
    # Also include any extras last_keys from metric snapshots
    for rec in state.runs.values():
        extras = (rec.metric.extras if rec.metric else None) or {}
        for k in extras.get("last_keys") or []:
            if isinstance(k, str) and k not in keys and k != "step":
                keys.append(k)
    return keys[:8]  # keep table readable


def build_run_comparison(
    state: CampaignState,
    *,
    objective: Objective,
) -> dict[str, Any]:
    """Structured comparison used by report.md / canvas."""
    keys = collect_compare_keys(state, objective)
    hib_map = {k: (k == objective.primary_metric and objective.higher_is_better) or k.endswith("_acc") or k in ("score", "eval_return", "accuracy") for k in keys}
    hib_map[objective.primary_metric] = objective.higher_is_better
    for k in keys:
        if k.endswith("_mse") or k.endswith("_loss") or k == "loss":
            hib_map[k] = False

    base = baseline_run(state)
    base_primary: float | None = None
    if base and base.metric and base.metric.best is not None:
        base_primary = float(base.metric.best)

    rows: list[dict[str, Any]] = []
    ordered = sorted(state.runs.values(), key=lambda r: (r.started_at or r.created_at or 0.0, r.created_at))
    for i, rec in enumerate(ordered, start=1):
        extrema = _read_metric_extrema(rec.run_dir, keys, higher_is_better=hib_map)
        # Prefer state metric for primary
        if rec.metric:
            if rec.metric.best is not None:
                extrema[objective.primary_metric]["best"] = float(rec.metric.best)
            if rec.metric.final is not None:
                extrema[objective.primary_metric]["final"] = float(rec.metric.final)

        primary_best = extrema.get(objective.primary_metric, {}).get("best")
        delta = None
        if primary_best is not None and base_primary is not None and rec.run_id != (base.run_id if base else None):
            delta = float(primary_best) - float(base_primary)

        is_baseline = bool(base and rec.run_id == base.run_id)
        when = rec.finished_at_cst or rec.started_at_cst
        if not when:
            ts = rec.finished_at or rec.started_at or rec.created_at
            when = format_cst(ts) if ts else "-"

        rows.append(
            {
                "index": i,
                "run_id": rec.run_id,
                "is_baseline": is_baseline,
                "status": rec.status,
                "gpu": rec.gpu,
                "time_cst": when,
                "started_at": rec.started_at,
                "finished_at": rec.finished_at,
                "started_at_cst": rec.started_at_cst,
                "finished_at_cst": rec.finished_at_cst,
                "overrides": _overrides_summary(rec),
                "direction": rec.explore_direction,
                "metrics": extrema,
                "delta_vs_baseline": delta,
                "worse_than_baseline": (
                    metric_worse(
                        value=float(primary_best),
                        reference=float(base_primary),
                        higher_is_better=objective.higher_is_better,
                    )
                    if primary_best is not None and base_primary is not None and not is_baseline
                    else None
                ),
            }
        )

    return {
        "primary_metric": objective.primary_metric,
        "higher_is_better": objective.higher_is_better,
        "metric_keys": keys,
        "baseline_run_id": base.run_id if base else None,
        "rows": rows,
    }


def render_comparison_markdown(compare: dict[str, Any]) -> str:
    keys: list[str] = list(compare.get("metric_keys") or [])
    primary = compare.get("primary_metric") or "metric"
    lines = [
        "## Run comparison (各次小实验 × 指标)",
        "",
        f"- primary: `{primary}` (higher_is_better={compare.get('higher_is_better')})",
        f"- baseline run: `{compare.get('baseline_run_id') or '-'}`",
        "",
    ]
    # Header
    metric_cols: list[str] = []
    for k in keys:
        metric_cols.append(f"{k}_best")
        metric_cols.append(f"{k}_final")
    header = (
        ["#", "time (CST)", "run", "status", "gpu", "overrides", f"Δ {primary}"]
        + metric_cols
    )
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "|".join(["---"] * len(header)) + "|")

    for row in compare.get("rows") or []:
        mark = "★ " if row.get("is_baseline") else ""
        delta = row.get("delta_vs_baseline")
        delta_s = "-" if delta is None else f"{delta:+.4f}"
        cells = [
            str(row.get("index")),
            str(row.get("time_cst") or "-"),
            f"{mark}`{row.get('run_id')}`",
            str(row.get("status")),
            "-" if row.get("gpu") is None else str(row.get("gpu")),
            str(row.get("overrides") or "-").replace("|", "/"),
            delta_s,
        ]
        metrics = row.get("metrics") or {}
        for k in keys:
            m = metrics.get(k) or {}
            b = m.get("best")
            f = m.get("final")
            cells.append("-" if b is None else f"{b:.4f}")
            cells.append("-" if f is None else f"{f:.4f}")
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    lines.append("_★ = baseline (seed) run. Δ = primary best − baseline best._")
    lines.append("")
    return "\n".join(lines)
