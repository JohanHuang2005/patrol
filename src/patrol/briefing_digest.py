"""Compact structured digests for patrol briefings (token-efficient context)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from patrol.decisions import max_queue_depth_for_gpus
from patrol.explore import DIRECTION_FAIL_LIMIT, baseline_run, exhausted_directions, metric_worse
from patrol.gpu import (
    gpus_excluded_other_user,
    launch_reserve_mb,
    max_jobs_per_gpu,
    pick_launch_gpu,
    query_compute_app_memory,
    query_gpus,
    resolve_gpu_allowlist,
)
from patrol.queue import pending_queue_count
from patrol.session import SessionStore, SkillRef
from patrol.state import CampaignState, RunRecord

# How many finished trials to keep in agent context (baseline/best always included).
EXPLORE_HISTORY_LIMIT = 40
HYPOTHESIS_MAX_CHARS = 160
EFFECTIVE_CONFIG_MAX_KEYS = 16


def _round_metric(val: float | None) -> float | None:
    if val is None:
        return None
    return round(float(val), 6)


def _load_hypotheses(store: SessionStore) -> dict[str, str]:
    """Map child_run_id → hypothesis text from journal trial events."""
    from patrol.events import iter_journal

    out: dict[str, str] = {}
    try:
        for row in iter_journal(store.dir, kinds={"trial"}):
            if row.get("action") != "enqueue":
                continue
            child = row.get("child_run_id")
            hyp = row.get("hypothesis")
            if child and hyp:
                text = str(hyp).strip().replace("\n", " ")
                if len(text) > HYPOTHESIS_MAX_CHARS:
                    text = text[: HYPOTHESIS_MAX_CHARS - 1] + "…"
                out[str(child)] = text
    except OSError:
        return {}
    return out


def _read_effective_config(rec: RunRecord, whitelist: list[str]) -> dict[str, Any] | None:
    """Prefer result_summary.json config (merged defaults); whitelist-filtered."""
    if not rec.run_dir:
        return None
    summary = Path(rec.run_dir) / "result_summary.json"
    if not summary.exists():
        return None
    try:
        data = json.loads(summary.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    cfg = data.get("config")
    if not isinstance(cfg, dict):
        return None
    if whitelist:
        keys = [k for k in whitelist if k in cfg][:EFFECTIVE_CONFIG_MAX_KEYS]
        return {k: cfg[k] for k in keys}
    # no whitelist — keep a small stable subset
    keys = list(cfg.keys())[:EFFECTIVE_CONFIG_MAX_KEYS]
    return {k: cfg[k] for k in keys}


def _run_row_base(rec: RunRecord, *, used_gpu_memory_mb: int | None = None) -> dict[str, Any]:
    row = {
        "run_id": rec.run_id,
        "status": rec.status,
        "best": _round_metric(rec.metric.best if rec.metric else None),
        "final": _round_metric(rec.metric.final if rec.metric else None),
        "trend": rec.trend,
        "gpu": rec.gpu,
        "started_at_cst": rec.started_at_cst,
        "finished_at_cst": rec.finished_at_cst,
        "direction": rec.explore_direction,
        "next_action": rec.next_action or "-",
    }
    if used_gpu_memory_mb is not None:
        row["used_gpu_memory_mb"] = used_gpu_memory_mb
    if rec.pid is not None:
        row["pid"] = rec.pid
    launch = rec.launch or {}
    overrides = launch.get("overrides") or []
    if overrides:
        row["overrides"] = list(overrides)
    if rec.explored_from:
        row["explored_from"] = rec.explored_from
    return row


def build_explore_history(
    store: SessionStore,
    state: CampaignState,
    ref: SkillRef,
    *,
    limit: int = EXPLORE_HISTORY_LIMIT,
) -> dict[str, Any]:
    """Prior tuning / problem-solving record: configs + effects for the agent."""
    cfg = ref.config or {}
    objective = cfg.get("objective") or {}
    higher = bool(objective.get("higher_is_better", True))
    primary = objective.get("primary_metric") or "primary"
    whitelist = [str(x) for x in (cfg.get("whitelist") or [])]
    hypotheses = _load_hypotheses(store)

    base = baseline_run(state)
    baseline_best: float | None = None
    if base and base.metric and base.metric.best is not None:
        baseline_best = float(base.metric.best)

    best_id: str | None = None
    best_val: float | None = None
    for rec in state.runs.values():
        if not rec.metric or rec.metric.best is None:
            continue
        val = float(rec.metric.best)
        if best_val is None:
            best_val, best_id = val, rec.run_id
        elif higher and val > best_val:
            best_val, best_id = val, rec.run_id
        elif not higher and val < best_val:
            best_val, best_id = val, rec.run_id

    def trial_entry(rec: RunRecord) -> dict[str, Any]:
        overrides = list((rec.launch or {}).get("overrides") or [])
        best = _round_metric(rec.metric.best if rec.metric else None)
        delta = None
        if best is not None and baseline_best is not None:
            delta = _round_metric(float(best) - baseline_best)
        outcome = "unknown"
        if rec.status in ("failed", "stalled"):
            outcome = "failed"
        elif best is not None and baseline_best is not None:
            outcome = (
                "worse"
                if metric_worse(value=float(best), reference=baseline_best, higher_is_better=higher)
                else "better_or_equal"
            )
        elif rec.status == "done" and best is None:
            outcome = "no_metric"
        entry: dict[str, Any] = {
            "run_id": rec.run_id,
            "status": rec.status,
            "overrides": overrides,
            "direction": rec.explore_direction,
            "parent": rec.explored_from,
            "best": best,
            "delta_vs_baseline": delta,
            "outcome": outcome,
            "finished_at_cst": rec.finished_at_cst,
            "terminal_reason": rec.terminal_reason,
        }
        effective = _read_effective_config(rec, whitelist)
        if effective:
            entry["effective"] = effective
        hyp = hypotheses.get(rec.run_id)
        if hyp:
            entry["hypothesis"] = hyp
        if rec.reference_metric is not None:
            entry["reference_at_enqueue"] = _round_metric(rec.reference_metric)
        return entry

    # Chronological finished trials (done/failed/stalled); keep skipped only if they had overrides
    finished: list[RunRecord] = [
        r
        for r in state.runs.values()
        if r.status in ("done", "failed", "stalled")
    ]
    finished.sort(key=lambda r: (r.finished_at or r.updated_at or r.created_at, r.created_at))

    # Always retain baseline + global best; fill remaining slots with latest others
    must_keep: set[str] = set()
    if base:
        must_keep.add(base.run_id)
    if best_id:
        must_keep.add(best_id)

    if len(finished) <= limit:
        selected = finished
    else:
        kept = [r for r in finished if r.run_id in must_keep]
        rest = [r for r in finished if r.run_id not in must_keep]
        # newest first for the remainder
        rest.sort(key=lambda r: (r.finished_at or r.updated_at or r.created_at), reverse=True)
        need = max(0, limit - len(kept))
        selected = kept + list(reversed(rest[:need]))
        selected.sort(key=lambda r: (r.finished_at or r.updated_at or r.created_at, r.created_at))

    trials = [trial_entry(r) for r in selected]

    baseline_block: dict[str, Any] | None = None
    if base:
        baseline_block = trial_entry(base)
        baseline_block["role"] = "baseline"
        if not baseline_block.get("overrides"):
            baseline_block["note"] = (
                "empty overrides = project default recipe; use `effective` as the anchor config"
            )

    global_best_block: dict[str, Any] | None = None
    if best_id and best_id in state.runs:
        gb = trial_entry(state.runs[best_id])
        gb["role"] = "global_best"
        global_best_block = gb

    dir_stats: list[dict[str, Any]] = []
    for direction, stats in sorted((state.explore_dirs or {}).items()):
        st = stats or {}
        dir_stats.append(
            {
                "direction": direction,
                "trials": int(st.get("trials") or 0),
                "consecutive_failures": int(st.get("consecutive_failures") or 0),
                "last_best": _round_metric(st.get("last_best")),
                "last_reference": _round_metric(st.get("last_reference")),
                "last_worse": st.get("last_worse"),
                "exhausted": int(st.get("consecutive_failures") or 0) >= DIRECTION_FAIL_LIMIT,
            }
        )

    return {
        "primary_metric": primary,
        "higher_is_better": higher,
        "baseline": baseline_block,
        "global_best": global_best_block,
        "trials": trials,
        "n_trials_shown": len(trials),
        "n_finished_total": len(finished),
        "direction_stats": dir_stats,
        "guidance": (
            "Before enqueue: read trials (overrides/effective + best/delta/outcome + hypothesis). "
            "Prefer forking from global_best (or baseline if best is baseline). "
            "Do not repeat overrides that already failed or regressed vs baseline. "
            "Interpret width/depth/lr relative to baseline.effective — not generic LLM defaults. "
            "Empty baseline overrides mean project defaults; never assume width=2 is 'wider' without checking."
        ),
    }


def format_explore_history_markdown(history: dict[str, Any]) -> str:
    """Human/agent-readable table of prior configs → effects."""
    lines = [
        "#### Explore history (config → effect)",
        str(history.get("guidance") or ""),
        "",
    ]
    base = history.get("baseline") or {}
    gb = history.get("global_best") or {}
    metric = history.get("primary_metric") or "metric"
    if base:
        eff = base.get("effective") or {}
        lines.append(
            f"- **Baseline** `{base.get('run_id')}`: {metric}={base.get('best')} · "
            f"overrides={base.get('overrides') or '[]'} · effective=`{json.dumps(eff, ensure_ascii=False)}`"
        )
    if gb and gb.get("run_id") != (base or {}).get("run_id"):
        lines.append(
            f"- **Global best** `{gb.get('run_id')}`: {metric}={gb.get('best')} · "
            f"overrides={gb.get('overrides')}"
        )
    elif gb:
        lines.append("- **Global best** = baseline (no explore beat it yet).")

    lines += [
        "",
        f"| status | {metric} | Δbase | outcome | direction | overrides | hypothesis |",
        "|---|---:|---:|---|---|---|---|",
    ]
    for t in history.get("trials") or []:
        if t.get("run_id") == (base or {}).get("run_id") and not t.get("parent"):
            # baseline already summarized above; still list for completeness with short row
            role = "baseline"
        else:
            role = t.get("status")
        ov = t.get("overrides") or []
        ov_s = ", ".join(str(x) for x in ov) if ov else "(empty)"
        if len(ov_s) > 72:
            ov_s = ov_s[:71] + "…"
        hyp = t.get("hypothesis") or ""
        if len(hyp) > 48:
            hyp = hyp[:47] + "…"
        delta = t.get("delta_vs_baseline")
        delta_s = "—" if delta is None else f"{delta:+.4f}" if isinstance(delta, (int, float)) else str(delta)
        best = t.get("best")
        best_s = "—" if best is None else str(best)
        lines.append(
            f"| {role} | {best_s} | {delta_s} | {t.get('outcome')} | "
            f"{t.get('direction') or '—'} | `{ov_s}` | {hyp or '—'} |"
        )

    exhausted = [d["direction"] for d in (history.get("direction_stats") or []) if d.get("exhausted")]
    if exhausted:
        lines += ["", f"- Exhausted directions: `{exhausted}`"]
    return "\n".join(lines)


def experiment_status_digest(store: SessionStore, ref: SkillRef) -> dict[str, Any]:
    """Structured run/GPU snapshot — replaces inline status.md in briefings."""
    cfg = ref.config or {}
    digest: dict[str, Any] = {
        "runtime_path": str(store.runtime_path),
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
        "packable_gpus": [],
        "gpu_table": [],
        "hardware": None,
        "excluded_other_user": [],
        "gpus_allowlist": cfg.get("gpus") or "all (any idle, this user)",
        "direction_exhausted": [],
        "explore_hint": (
            "Prefer overrides expected to beat baseline/global best; "
            f"after {DIRECTION_FAIL_LIMIT} consecutive regressions on the same knob set, "
            "change direction (do not keep tweaking the same keys)."
        ),
        "packing_hint": (
            "Default max_jobs_per_gpu=1 (one job/card) until GPU mem is observed; "
            "then patrol_update_hardware to set launch_reserve_mb≈need_mb*1.2–1.5 and raise max_jobs_per_gpu."
        ),
        "explore_history": None,
    }
    if not store.state_path.exists():
        return digest

    try:
        state = CampaignState.from_dict(json.loads(store.state_path.read_text(encoding="utf-8")))
    except Exception:  # noqa: BLE001
        return digest

    digest["queue_len"] = pending_queue_count(state)
    cap = max_queue_depth_for_gpus(cfg.get("gpus"), hardware=cfg.get("hardware"))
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
    pid_mem = query_compute_app_memory()

    for rec in state.runs.values():
        mem = pid_mem.get(int(rec.pid)) if rec.pid is not None else None
        row = _run_row_base(rec, used_gpu_memory_mb=mem)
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

    digest["explore_history"] = build_explore_history(store, state, ref)

    from patrol.campaign import HardwareConfig

    hw = HardwareConfig.from_dict(cfg.get("hardware") if isinstance(cfg.get("hardware"), dict) else None)
    digest["hardware"] = hw.to_dict()
    gpus = query_gpus(hardware=hw)
    digest["excluded_other_user"] = gpus_excluded_other_user(gpus, hardware=hw)
    allowlist = resolve_gpu_allowlist(cfg.get("gpus"), hardware=hw)
    jobs_by_gpu: dict[int, int] = {}
    for r in state.runs.values():
        if r.status in ("running", "quiet") and r.gpu is not None:
            jobs_by_gpu[int(r.gpu)] = jobs_by_gpu.get(int(r.gpu), 0) + 1
    job_cap = max_jobs_per_gpu(hw)
    digest["gpu_table"] = [
        {
            "index": g.index,
            "mem_used_mb": g.mem_used_mb,
            "free_mb": g.free_mb,
            "util_pct": g.util_pct,
            "session_jobs": jobs_by_gpu.get(g.index, 0),
            "in_allowlist": g.index in allowlist,
            "blocked_by_other_user": g.blocked_by_other_user,
        }
        for g in gpus
        if g.index in allowlist or g.blocked_by_other_user
    ]
    # Legacy field: util-idle and under job cap (for older prompts)
    digest["idle_gpus"] = [
        g.index
        for g in gpus
        if g.check_idle(hw)
        and g.index in allowlist
        and (job_cap is None or jobs_by_gpu.get(g.index, 0) < job_cap)
    ]
    digest["packable_gpus"] = []
    planned_jobs = dict(jobs_by_gpu)
    planned_mb: dict[int, int] = {}
    while True:
        idx = pick_launch_gpu(
            cfg.get("gpus"),
            hardware=hw,
            planned_mb=planned_mb,
            planned_jobs=planned_jobs,
            infos=gpus,
        )
        if idx is None:
            break
        digest["packable_gpus"].append(idx)
        planned_jobs[idx] = planned_jobs.get(idx, 0) + 1
        planned_mb[idx] = planned_mb.get(idx, 0) + launch_reserve_mb(hw)
        # Cap briefing list length
        if len(digest["packable_gpus"]) >= 16:
            break
    samples = [
        r.get("used_gpu_memory_mb")
        for r in digest["running"]
        if isinstance(r.get("used_gpu_memory_mb"), int)
    ]
    if samples:
        need = max(samples)
        digest["packing_hint"] = (
            f"Observed running used_gpu_memory_mb samples={samples} (max={need}). "
            f"Consider patrol_update_hardware launch_reserve_mb≈{int(need * 1.3)} "
            f"and raise max_jobs_per_gpu when free_mb allows "
            f"(current hardware={digest['hardware']})."
        )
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
        "- Explore: config-only via `patrol_enqueue`; aim to beat baseline/global best.",
        f"- Same-direction consecutive regressions ≥{DIRECTION_FAIL_LIMIT} → `direction_exhausted` — change knobs/logic.",
        "- **Read Original brief + `explore_history` before enqueue** (order, allowed values, prior outcomes).",
        "- One whitelist key per trial relative to seed/defaults; do not inherit parent overrides.",
        "- Prefer `patrol_enqueue` from `explore_history.global_best` (or baseline); avoid repeating regressed overrides.",
        "- New attempt = new run_dir; do not kill mid-train.",
        "- Enqueue when queue has capacity (`queue_len < queue_capacity` in digest).",
        "- Queued siblings stay queued. Cancel invalid queued runs with `patrol_queue_cancel` (never running).",
        "- If `enqueue_backpressure=true`, wait for launch/completion or cancel invalid queued items first.",
        "- GPUs with other Linux users' compute apps are excluded (`excluded_other_user`).",
        "- GPU packing: default `max_jobs_per_gpu=1`; after observing `used_gpu_memory_mb`, "
        "call `patrol_update_hardware` to tune `launch_reserve_mb` / `max_jobs_per_gpu` / `idle_min_free_mb`.",
        "- Human-reviewed whitelist/objective/gpus/seed/project_root stay immutable after approve.",
    ]
    if not approved:
        notes = cfg.get("proposal_notes") or {}
        if not notes:
            plan = store.load_plan()
            if plan is not None:
                notes = plan.resolved_intent().proposal_notes or {}
        if notes:
            lines.append(f"- proposal_notes: `{json.dumps(notes, ensure_ascii=False)}`")

    digest = experiment_status_digest(store, ref)
    history = digest.get("explore_history") or {}
    # Keep ops digest smaller: history also rendered as markdown below.
    digest_for_json = dict(digest)
    if history:
        # Still include structured history in JSON (agent tools may parse it).
        digest_for_json["explore_history"] = history

    lines += [
        "",
        "#### Ops digest (read paths above; progress/results via patrol report)",
        "```json",
        json.dumps(digest_for_json, ensure_ascii=False, indent=2),
        "```",
    ]
    if history and (history.get("trials") or history.get("baseline")):
        lines += ["", format_explore_history_markdown(history)]
    queued = digest.get("queued") or []
    if queued:
        lines += ["", "#### Queued (cancel invalid with `patrol_queue_cancel`)", ""]
        for row in queued:
            ov = row.get("overrides") or []
            parent = row.get("explored_from") or "-"
            ov_s = ", ".join(str(x) for x in ov) if ov else "-"
            lines.append(f"- `{row.get('run_id')}` parent=`{parent}` overrides=`{ov_s}`")
    if digest.get("direction_exhausted"):
        lines += [
            "",
            f"**换方向**：`{digest['direction_exhausted']}` 已连续失败，禁止同方向 enqueue。",
        ]
    return "\n".join(lines)
