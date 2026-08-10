"""Dynamic next-wake scheduling shared by all skills."""

from __future__ import annotations

import time
from typing import Iterable

from patrol.session import ScheduleSpec, SessionStore
from patrol.skills.base import TriggerEvent
from patrol.transcript import append_event
from patrol.changes import record_change


DEFAULT_POLICY = {
    "run_finished": 0.5,  # multiply interval
    "stalled": 0.33,
    "failed": 0.5,
    "plateau": 0.75,
    "download_failed": 0.5,
    "download_ok": 1.5,
    # Legacy aliases from pre-download upload skill.
    "upload_failed": 0.5,
    "upload_ok": 1.5,
    "quiet": 1.25,
    "needs_attention": 0.5,
}


def ensure_schedule(store: SessionStore) -> ScheduleSpec:
    sch = store.load_schedule()
    if sch.current_interval_sec is None:
        sch.current_interval_sec = sch.initial_interval_sec
    if not sch.policy:
        sch.policy = dict(DEFAULT_POLICY)
    store.save_schedule(sch)
    return sch


def set_interval(
    store: SessionStore,
    interval_sec: int,
    *,
    reason: str = "manual",
    wake_now: bool = False,
) -> ScheduleSpec:
    sch = ensure_schedule(store)
    lo, hi = sch.min_interval_sec, sch.max_interval_sec
    interval_sec = max(lo, min(hi, int(interval_sec)))
    prev = sch.current_interval_sec or sch.initial_interval_sec
    sch.current_interval_sec = interval_sec
    sch.next_wake_at = time.time() if wake_now else time.time() + interval_sec
    sch.adjust_log.append(
        {
            "ts": time.time(),
            "reason": reason,
            "from": prev,
            "to": interval_sec,
        }
    )
    store.save_schedule(sch)
    plan = store.load_plan()
    if plan:
        plan.schedule = sch
        store.save_plan(plan, snapshot=False)
    append_event(
        store,
        role="system",
        content=f"schedule set interval={interval_sec}s reason={reason}",
        event_type="schedule_change",
    )
    record_change(
        store,
        kind="schedule_change",
        summary=f"{prev} -> {interval_sec} ({reason})",
        payload={"from": prev, "to": interval_sec, "reason": reason},
    )
    return sch


def apply_triggers(store: SessionStore, events: Iterable[TriggerEvent]) -> ScheduleSpec:
    sch = ensure_schedule(store)
    policy = {**DEFAULT_POLICY, **(sch.policy or {})}
    cur = float(sch.current_interval_sec or sch.initial_interval_sec)
    changed = False
    reasons: list[str] = []
    for ev in events:
        factor = policy.get(ev.name)
        if factor is None:
            continue
        new = max(sch.min_interval_sec, min(sch.max_interval_sec, int(cur * float(factor))))
        if new != int(cur):
            reasons.append(f"{ev.name}*{factor}->{new}")
            cur = float(new)
            changed = True
    if changed:
        return set_interval(store, int(cur), reason=";".join(reasons))
    # still advance next wake based on current interval
    sch.last_wake_at = time.time()
    sch.next_wake_at = time.time() + float(sch.current_interval_sec or sch.initial_interval_sec)
    store.save_schedule(sch)
    return sch


def sleep_remaining(store: SessionStore) -> float:
    sch = ensure_schedule(store)
    if sch.next_wake_at is None:
        return 0.0
    return max(0.0, float(sch.next_wake_at) - time.time())
