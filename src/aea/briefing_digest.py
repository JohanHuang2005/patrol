"""Compact structured digests for patrol briefings (token-efficient context)."""

from __future__ import annotations

import json
from typing import Any

from aea.decisions import max_queue_depth_for_gpus
from aea.explore import DIRECTION_FAIL_LIMIT, exhausted_directions
from aea.gpu import gpus_excluded_other_user, query_gpus, resolve_gpu_allowlist
from aea.queue import pending_queue_count
from aea.session import SessionStore, SkillRef
from aea.state import CampaignState


def experiment_status_digest(store: SessionStore, ref: SkillRef) -> dict[str, Any]:
    """Structured run/GPU snapshot — replaces inline status.md in briefings."""
    cfg = ref.config or {}
    digest: dict[str, Any] = {
        "status_path": str(store.dir / "status.md"),
        "state_path": str(store.state_path),
        "queue_len": 0,
        "queue_capacity": 0,
        "enqueue_backpressure": False,
        "launched_runs": 0,
        "llm_calls": 0,
        "await_pi": [],
        "running": [],
        "queued": [],
        "recent_done": [],
        "best_run": None,
        "idle_gpus": [],
        "excluded_other_user": [],
        "gpus_allowlist": cfg.get("gpus") or "all (any idle, this user)",
        "direction_exhausted": [],
        "explore_hint": (
            "Prefer overrides expected to beat baseline/global best; "
            f"after {DIRECTION_FAIL_LIMIT} consecutive regressions on the same knob set, "
            "change direction (do not keep tweaking the same keys)."
        ),
    }
    if not store.state_path.exists():
        return digest

    try:
        state = CampaignState.from_dict(json.loads(store.state_path.read_text(encoding="utf-8")))
    except Exception:  # noqa: BLE001
        return digest

    digest["queue_len"] = pending_queue_count(state)
    cap = max_queue_depth_for_gpus(cfg.get("gpus"))
    digest["queue_capacity"] = cap
    digest["enqueue_backpressure"] = digest["queue_len"] >= cap
    digest["launched_runs"] = state.launched_runs
    digest["llm_calls"] = state.llm_calls
    digest["direction_exhausted"] = exhausted_directions(state)
    if digest["direction_exhausted"]:
        digest["explore_hint"] = (
            f"CRITICAL: directions {digest['direction_exhausted']} exhausted — "
            "enqueue with a different key set / hypothesis; do not continue same direction."
        )

    objective = cfg.get("objective") or {}
    higher = bool(objective.get("higher_is_better", True))
    best_id: str | None = None
    best_val: float | None = None

    for rec in state.runs.values():
        row = {
            "run_id": rec.run_id,
            "status": rec.status,
            "best": rec.metric.best if rec.metric else None,
            "final": rec.metric.final if rec.metric else None,
            "trend": rec.trend,
            "gpu": rec.gpu,
            "started_at_cst": rec.started_at_cst,
            "finished_at_cst": rec.finished_at_cst,
            "direction": rec.explore_direction,
            "next_action": rec.next_action or "-",
        }
        if rec.next_action == "await_pi":
            digest["await_pi"].append(row)
        elif rec.status in ("running", "quiet"):
            digest["running"].append(row)
        elif rec.status == "queued":
            digest["queued"].append(row)
        elif rec.status == "done":
            digest["recent_done"].append(row)

        if rec.metric and rec.metric.best is not None:
            val = rec.metric.best
            if best_val is None:
                best_val, best_id = val, rec.run_id
            elif higher and val > best_val:
                best_val, best_id = val, rec.run_id
            elif not higher and val < best_val:
                best_val, best_id = val, rec.run_id

    digest["recent_done"] = sorted(
        digest["recent_done"],
        key=lambda r: r.get("best") if r.get("best") is not None else float("inf"),
        reverse=higher,
    )[:3]

    if best_id is not None:
        digest["best_run"] = {"run_id": best_id, "best": best_val}

    gpus = query_gpus()
    digest["excluded_other_user"] = gpus_excluded_other_user(gpus)
    allowlist = resolve_gpu_allowlist(cfg.get("gpus"))
    reserved = {
        r.gpu
        for r in state.runs.values()
        if r.status in ("running", "quiet") and r.gpu is not None
    }
    digest["idle_gpus"] = [
        g.index
        for g in gpus
        if g.is_idle and g.index in allowlist and g.index not in reserved
    ]
    return digest


def format_experiment_briefing_block(store: SessionStore, ref: SkillRef, *, approved: bool) -> str:
    cfg = ref.config or {}
    lines = [
        "### Experiment-skill (approved plan config)",
        f"- project_root: `{cfg.get('project_root')}`",
        f"- objective: `{json.dumps(cfg.get('objective') or {}, ensure_ascii=False)}`",
        f"- gpus: `{cfg.get('gpus') or 'all (any idle, this user)'}`",
        f"- whitelist: `{cfg.get('whitelist')}`",
        f"- seed: `{json.dumps(cfg.get('seed') or {}, ensure_ascii=False)}`",
        "- Explore: config-only via `aea_enqueue`; aim to beat baseline/global best.",
        f"- Same-direction consecutive regressions ≥{DIRECTION_FAIL_LIMIT} → `direction_exhausted` — change knobs/logic.",
        "- New attempt = new run_dir; do not kill mid-train.",
        "- Enqueue when queue has capacity (`queue_len < queue_capacity` in digest).",
        "- New enqueue from the same parent replaces its pending queued siblings (latest hypothesis wins).",
        "- If `enqueue_backpressure=true`, wait for launch/completion before enqueueing more.",
        "- GPUs with other Linux users' compute apps are excluded (`excluded_other_user`).",
    ]
    if not approved:
        notes = cfg.get("proposal_notes") or {}
        if notes:
            lines.append(f"- proposal_notes: `{json.dumps(notes, ensure_ascii=False)}`")

    digest = experiment_status_digest(store, ref)
    lines += [
        "",
        "#### Ops digest (read paths above instead of re-reading status.md)",
        "```json",
        json.dumps(digest, ensure_ascii=False, indent=2),
        "```",
    ]
    if digest.get("direction_exhausted"):
        lines += [
            "",
            f"**换方向**：`{digest['direction_exhausted']}` 已连续失败，禁止同方向 enqueue。",
        ]
    return "\n".join(lines)
