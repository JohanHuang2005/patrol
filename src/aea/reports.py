from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from aea.budgets import effective_budgets
from aea.campaign import CampaignSpec
from aea.decisions import max_queue_depth_for_gpus
from aea.gpu import GpuInfo, query_gpus, resolve_gpu_allowlist
from aea.queue import append_jsonl, pending_queue_count
from aea.state import CampaignState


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
) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    gpus = query_gpus()
    status_path = report_dir / "status.md"
    sources_path = report_dir / "status.md.sources.json"
    ticks_path = report_dir / "ticks.jsonl"
    summary_path = report_dir / "campaign_summary.json"

    md = render_status_md(
        spec=spec,
        state=state,
        gpus=gpus,
        tick_actions=tick_actions,
        notes=notes or [],
        token_summary=_load_token_summary(report_dir),
    )
    status_path.write_text(md, encoding="utf-8")

    sources = {
        "sources": [
            {"type": "campaign", "ref": spec.name, "note": "AEA explore campaign"},
            {"type": "state", "ref": str(state.name), "note": f"runs={len(state.runs)}"},
            *[
                {"type": "run_dir", "ref": r.run_dir, "note": r.status}
                for r in state.runs.values()
                if r.run_dir
            ],
        ]
    }
    sources_path.write_text(json.dumps(sources, indent=2, ensure_ascii=False), encoding="utf-8")

    tick_row = {
        "ts": time.time(),
        "campaign": spec.name,
        "stopped": state.stopped,
        "stopped_reason": state.stopped_reason,
        "launched_runs": state.launched_runs,
        "llm_calls": state.llm_calls,
        "queue_len": len(state.queue_order),
        "actions": tick_actions,
        "gpus": [g.__dict__ for g in gpus],
        "runs": [
            {
                "run_id": r.run_id,
                "status": r.status,
                "best": r.metric.best if r.metric else None,
                "final": r.metric.final if r.metric else None,
                "trend": r.trend,
                "gpu": r.gpu,
            }
            for r in state.runs.values()
        ],
    }
    append_jsonl(ticks_path, tick_row)

    summary = {
        "name": spec.name,
        "mode": spec.mode,
        "updated_at": time.time(),
        "started_at": state.started_at,
        "stopped": state.stopped,
        "stopped_reason": state.stopped_reason,
        "launched_runs": state.launched_runs,
        "llm_calls": state.llm_calls,
        "objective": {
            "primary_metric": spec.objective.primary_metric,
            "higher_is_better": spec.objective.higher_is_better,
        },
        "best_run": _best_run_summary(state, spec),
        "run_count": len(state.runs),
    }
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    # Workflow-guide-aligned structured layer (campaign-level, not GTT run-level)
    session_id = spec.name.removeprefix("session_") if spec.name.startswith("session_") else spec.name
    experiment_summary = {
        "schema": "aea_experiment_summary_v1",
        "session_id": session_id,
        "campaign": spec.name,
        "mode": spec.mode,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "objective": summary["objective"],
        "best_run": summary["best_run"],
        "run_count": summary["run_count"],
        "launched_runs": state.launched_runs,
        "llm_calls": state.llm_calls,
        "artifacts": {
            "status_md": str(status_path),
            "ticks_jsonl": str(ticks_path),
            "decisions_jsonl": str(report_dir / "decisions.jsonl"),
            "llm_chat_log": str(report_dir / "llm_chat.log"),
            "token_usage_jsonl": str(report_dir / "token_usage.jsonl"),
            "token_usage_summary": str(report_dir / "token_usage_summary.json"),
            "state_json": "state.json (same records dir)",
        },
        "runs": [
            {
                "run_id": r.run_id,
                "status": r.status,
                "best": r.metric.best if r.metric else None,
                "final": r.metric.final if r.metric else None,
                "run_dir": r.run_dir,
                "variant": (r.launch or {}).get("variant") if r.launch else None,
            }
            for r in state.runs.values()
        ],
    }
    (report_dir / "experiment_summary.json").write_text(
        json.dumps(experiment_summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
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
) -> str:
    lines: list[str] = []
    lines.append(f"# 监督任务 Status — `{spec.name}`")
    lines.append("")
    lines.append(f"- Updated: `{time.strftime('%Y-%m-%d %H:%M:%S')}`")
    lines.append(f"- Mode: `{spec.mode}`")
    lines.append(f"- Stopped: `{state.stopped}` ({state.stopped_reason or '-'})")
    budgets = effective_budgets(state, spec)
    lines.append(f"- Launched runs: `{state.launched_runs}` / max `{budgets.max_runs}` (frozen)")
    lines.append(f"- LLM calls: `{state.llm_calls}` / max `{budgets.max_llm_calls}` (frozen)")
    lines.append(f"- Queue: `{pending_queue_count(state)}` / max `{max_queue_depth_for_gpus(spec.gpus)}`")
    lines.append(
        f"- GPUs allowlist: `{spec.gpus if spec.gpus else 'all (any idle)'}` (fill idle in parallel)"
    )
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
    lines.append("| index | name | mem used/total (MB) | util% | procs | idle |")
    lines.append("|------:|------|--------------------:|------:|------:|:----:|")
    allowed = set(resolve_gpu_allowlist(spec.gpus))
    for g in gpus:
        mark = "yes" if g.is_idle and g.index in allowed else ("idle*" if g.is_idle else "no")
        lines.append(
            f"| {g.index} | {g.name} | {g.mem_used_mb}/{g.mem_total_mb} | {g.util_pct} | {g.processes} | {mark} |"
        )
    lines.append("")
    lines.append("## Runs")
    lines.append("")
    lines.append("| run_id | status | best | final | trend | gpu | next |")
    lines.append("|--------|--------|------|-------|-------|----:|------|")
    for r in sorted(state.runs.values(), key=lambda x: x.created_at):
        best = f"{r.metric.best:.4f}" if r.metric and r.metric.best is not None else "-"
        final = f"{r.metric.final:.4f}" if r.metric and r.metric.final is not None else "-"
        gpu = "-" if r.gpu is None else str(r.gpu)
        lines.append(
            f"| `{r.run_id}` | {r.status} | {best} | {final} | {r.trend} | {gpu} | {r.next_action or '-'} |"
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
