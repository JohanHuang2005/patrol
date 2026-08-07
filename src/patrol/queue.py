from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from patrol.campaign import LaunchBlock
from patrol.naming import queue_run_id
from patrol.state import CampaignState, MetricSnapshot, RunRecord, RunStatus


def enqueue_launch(
    state: CampaignState,
    block: LaunchBlock,
    *,
    label: str | None = None,
    explored_from: str | None = None,
) -> RunRecord:
    run_id = queue_run_id(block)
    while run_id in state.runs:
        run_id = f"{run_id}_{int(time.time()) % 10000}"
    rec = RunRecord(
        run_id=run_id,
        status="queued",
        label=label or f"{block.method}/{block.variant}/s{block.seed}",
        launch=block.to_dict(),
        explored_from=explored_from,
        next_action="await_gpu",
    )
    state.runs[run_id] = rec
    state.queue_order.append(run_id)
    return rec


def attach_existing(
    state: CampaignState,
    *,
    run_dir: Path,
    label: str | None = None,
    gpu: int | None = None,
) -> RunRecord:
    run_id = f"attach_{run_dir.name}"
    if run_id in state.runs:
        return state.runs[run_id]
    rec = RunRecord(
        run_id=run_id,
        status="running",
        label=label or run_dir.name,
        run_dir=str(run_dir),
        gpu=gpu,
        next_action="monitor",
    )
    rec.mark_started()
    state.runs[run_id] = rec
    return rec


def pending_queue_count(state: CampaignState) -> int:
    return sum(1 for rid in state.queue_order if state.runs.get(rid) and state.runs[rid].status == "queued")


def cancel_queued_run(state: CampaignState, rec: RunRecord, *, reason: str) -> None:
    """Drop a queued run so newer explore decisions can take its slot."""
    if rec.run_id in state.queue_order:
        state.queue_order = [x for x in state.queue_order if x != rec.run_id]
    rec.status = "skipped"
    rec.terminal_reason = reason
    rec.next_action = "superseded"
    rec.updated_at = time.time()


def supersede_queued_from_parent(state: CampaignState, from_run_id: str) -> list[str]:
    """Cancel pending queued children from the same parent (latest Pi decision wins)."""
    cancelled: list[str] = []
    for rec in state.runs.values():
        if rec.explored_from != from_run_id or rec.status != "queued":
            continue
        cancel_queued_run(state, rec, reason=f"superseded_by_new_enqueue_from:{from_run_id}")
        cancelled.append(rec.run_id)
    return cancelled


def pop_next_queued(state: CampaignState) -> RunRecord | None:
    while state.queue_order:
        rid = state.queue_order[0]
        rec = state.runs.get(rid)
        if rec is None or rec.status != "queued":
            state.queue_order.pop(0)
            continue
        return rec
    return None


def mark_launched(state: CampaignState, rec: RunRecord, *, gpu: int, tmux: str, run_dir: str | None) -> None:
    if rec.run_id in state.queue_order:
        state.queue_order = [x for x in state.queue_order if x != rec.run_id]
    rec.status = "running"
    rec.gpu = gpu
    rec.tmux_session = tmux
    rec.run_dir = run_dir
    rec.next_action = "monitor"
    rec.mark_started()
    state.launched_runs += 1


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def update_metric(rec: RunRecord, snap: MetricSnapshot, *, higher_is_better: bool) -> None:
    prev = rec.metric
    best = snap.best if snap.best is not None else snap.primary
    if prev and prev.best is not None and best is not None:
        if higher_is_better:
            best = max(prev.best, best)
        else:
            best = min(prev.best, best)
    elif prev and prev.best is not None and best is None:
        best = prev.best
    snap.best = best
    snap.final = snap.final if snap.final is not None else snap.primary
    if snap.final is None and prev:
        snap.final = prev.final
    if prev and prev.primary is not None and snap.primary is not None:
        delta = snap.primary - prev.primary
        if abs(delta) < 1e-9:
            rec.trend = "flat"
        elif (delta > 0) == higher_is_better:
            rec.trend = "rising"
        else:
            rec.trend = "falling"
    rec.metric = snap
    if snap.primary is not None:
        rec.last_metric_at = snap.updated_at
    rec.updated_at = time.time()


def set_status(rec: RunRecord, status: RunStatus, *, reason: str | None = None, next_action: str = "") -> None:
    rec.status = status
    rec.terminal_reason = reason
    if next_action:
        rec.next_action = next_action
    rec.updated_at = time.time()
    if status in ("done", "failed", "stalled", "skipped"):
        rec.mark_finished()
