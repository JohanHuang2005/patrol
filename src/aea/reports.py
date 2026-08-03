from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from aea.budgets import effective_budgets
from aea.campaign import CampaignSpec
from aea.decisions import max_queue_depth_for_gpus
from aea.events import append_event
from aea.explore import exhausted_directions
from aea.gpu import GpuInfo, gpus_excluded_other_user, query_gpus, resolve_gpu_allowlist
from aea.queue import append_jsonl, pending_queue_count
from aea.state import CampaignState
from aea.timefmt import format_cst


def _verbose_records() -> bool:
    return str(os.environ.get("AEA_VERBOSE_RECORDS", "0")).strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _load_token_summary(report_dir: Path) -> dict[str, Any] | None:
    path = report_dir / "token_usage_summary.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    return data if isinstance(data, dict) else None


def write_tick_artifacts(
    *,
    spec: CampaignSpec,
    state: CampaignState,
    report_dir: Path,
    tick_actions: list[dict[str, Any]],
    notes: list[str] | None = None,
    gpus: list[GpuInfo] | None = None,
) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    gpus = gpus if gpus is not None else query_gpus()
    excluded = gpus_excluded_other_user(gpus)
    status_path = report_dir / "status.md"

    md = render_status_md(
        spec=spec,
        state=state,
        gpus=gpus,
        tick_actions=tick_actions,
        notes=notes or [],
        token_summary=_load_token_summary(report_dir),
        excluded_other_user=excluded,
    )
    status_path.write_text(md, encoding="utf-8")

    ts = time.time()
    tick_row = {
        "campaign": spec.name,
        "stopped": state.stopped,
        "stopped_reason": state.stopped_reason,
        "launched_runs": state.launched_runs,
        "llm_calls": state.llm_calls,
        "queue_len": len(state.queue_order),
        "actions": tick_actions,
        "excluded_other_user": excluded,
        "idle_pool": resolve_gpu_allowlist(spec.gpus),
        "notes": notes or [],
        "runs": [
            {
                "run_id": r.run_id,
                "status": r.status,
                "best": r.metric.best if r.metric else None,
                "final": r.metric.final if r.metric else None,
                "gpu": r.gpu,
                "started_at_cst": r.started_at_cst,
                "finished_at_cst": r.finished_at_cst,
            }
            for r in state.runs.values()
        ],
    }
    append_event(report_dir, kind="tick", payload=tick_row, ts=ts)

    # Legacy ticks.jsonl only when verbose (old tooling / deep debug)
    if _verbose_records():
        append_jsonl(
            report_dir / "ticks.jsonl",
            {
                "ts": ts,
                "ts_cst": format_cst(ts),
                **tick_row,
                "gpus": [g.__dict__ for g in gpus],
            },
        )
        sources = {
            "sources": [
                {"type": "campaign", "ref": spec.name, "note": "AEA explore campaign"},
                {"type": "state", "ref": str(state.name), "note": f"runs={len(state.runs)}"},
            ]
        }
        (report_dir / "status.md.sources.json").write_text(
            json.dumps(sources, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    return status_path


def render_status_md(
    *,
    spec: CampaignSpec,
    state: CampaignState,
    gpus: list[GpuInfo],
    tick_actions: list[dict[str, Any]],
    notes: list[str],
    token_summary: dict[str, Any] | None = None,
    excluded_other_user: list[int] | None = None,
) -> str:
    excluded_other_user = (
        excluded_other_user if excluded_other_user is not None else gpus_excluded_other_user(gpus)
    )
    lines: list[str] = []
    lines.append(f"# 监督任务 Status — `{spec.name}`")
    lines.append("")
    lines.append(f"- Updated: `{format_cst()}`")
    lines.append(f"- Mode: `{spec.mode}`")
    lines.append(f"- Stopped: `{state.stopped}` ({state.stopped_reason or '-'})")
    budgets = effective_budgets(state, spec)
    lines.append(f"- Launched runs: `{state.launched_runs}` / max `{budgets.max_runs}` (frozen)")
    lines.append(f"- LLM calls: `{state.llm_calls}` / max `{budgets.max_llm_calls}` (frozen)")
    lines.append(f"- Queue: `{pending_queue_count(state)}` / max `{max_queue_depth_for_gpus(spec.gpus)}`")
    pool = resolve_gpu_allowlist(spec.gpus)
    lines.append(
        f"- GPUs allowlist: `{spec.gpus if spec.gpus else 'all (any idle, this user)'}` "
        f"— usable pool `{pool}` (sessions may share; fill idle in parallel)"
    )
    lines.append(f"- excluded_other_user: `{excluded_other_user}`")
    exhausted = exhausted_directions(state)
    if exhausted:
        lines.append(f"- direction_exhausted: `{exhausted}` — change explore knobs/logic")
    lines.append("")
    lines.append(
        f"- Budget lock: `max_runs={budgets.max_runs}` "
        f"`max_llm_calls={budgets.max_llm_calls}` "
        f"`max_wall_hours={budgets.max_wall_hours}` "
        "(human-owned; internal spec edits by agent are ignored)"
    )
    if token_summary and isinstance(token_summary.get("totals"), dict):
        t = token_summary["totals"]
        lines.append("## Token usage (local LLM)")
        lines.append("")
        lines.append(
            f"- Campaign total: `{t.get('total', 0)}` tokens "
            f"(in=`{t.get('input', 0)}` out=`{t.get('output', 0)}` "
            f"api_calls=`{t.get('api_calls', 0)}` patrols=`{t.get('patrols', 0)}`)"
        )
        last = token_summary.get("last_patrol") or {}
        if last:
            lines.append(
                f"- Last patrol: `{last.get('total', 0)}` "
                f"(in=`{last.get('input', 0)}` out=`{last.get('output', 0)}` "
                f"api_calls=`{last.get('api_calls', 0)}` @ `{last.get('ts_human', '-')}`)"
            )
        by_model = token_summary.get("by_model") or {}
        if by_model:
            parts = [f"`{m}`={v.get('total', 0)}" for m, v in by_model.items()]
            lines.append(f"- By model: {', '.join(parts)}")
        lines.append("")
    lines.append("## GPUs")
    lines.append("")
    lines.append("| index | name | mem used/total (MB) | util% | procs | other_user | idle |")
    lines.append("|------:|------|--------------------:|------:|------:|-----------:|:----:|")
    allowed = set(pool)
    for g in gpus:
        if g.blocked_by_other_user:
            mark = "blocked"
        elif g.is_idle and g.index in allowed:
            mark = "yes"
        elif g.is_idle:
            mark = "idle*"
        else:
            mark = "no"
        other = ",".join(g.other_user_names) if g.other_user_names else "-"
        lines.append(
            f"| {g.index} | {g.name} | {g.mem_used_mb}/{g.mem_total_mb} | "
            f"{g.util_pct} | {g.processes} | {other} | {mark} |"
        )
    lines.append("")
    lines.append("## Runs")
    lines.append("")
    lines.append("| # | run_id | status | best | final | gpu | started (CST) | finished (CST) | next |")
    lines.append("|--:|--------|--------|------|-------|----:|---------------|----------------|------|")
    for i, r in enumerate(sorted(state.runs.values(), key=lambda x: x.created_at), start=1):
        best = f"{r.metric.best:.4f}" if r.metric and r.metric.best is not None else "-"
        final = f"{r.metric.final:.4f}" if r.metric and r.metric.final is not None else "-"
        gpu = "-" if r.gpu is None else str(r.gpu)
        started = r.started_at_cst or (format_cst(r.started_at) if r.started_at else "-")
        finished = r.finished_at_cst or (format_cst(r.finished_at) if r.finished_at else "-")
        lines.append(
            f"| {i} | `{r.run_id}` | {r.status} | {best} | {final} | {gpu} | "
            f"{started} | {finished} | {r.next_action or '-'} |"
        )
    lines.append("")
    lines.append("## This tick")
    lines.append("")
    if not tick_actions:
        lines.append("_No actions._")
    else:
        for a in tick_actions:
            lines.append(f"- `{json.dumps(a, ensure_ascii=False)}`")
    if notes:
        lines.append("")
        lines.append("## Notes")
        lines.append("")
        for n in notes:
            lines.append(f"- {n}")
    lines.append("")
    return "\n".join(lines)


def _best_run_summary(state: CampaignState, spec: CampaignSpec) -> dict[str, Any] | None:
    best_id = None
    best_val = None
    for r in state.runs.values():
        if not r.metric or r.metric.best is None:
            continue
        val = r.metric.best
        if best_val is None:
            best_val, best_id = val, r.run_id
        elif spec.objective.higher_is_better and val > best_val:
            best_val, best_id = val, r.run_id
        elif not spec.objective.higher_is_better and val < best_val:
            best_val, best_id = val, r.run_id
    if best_id is None:
        return None
    r = state.runs[best_id]
    return {"run_id": best_id, "best": best_val, "status": r.status, "run_dir": r.run_dir}
