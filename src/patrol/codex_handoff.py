"""Patrol-owned state for one asynchronous Codex handoff."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from patrol.codex_bridge import NotificationOutbox
from patrol.session import ScheduleSpec, SessionStore


HANDOFF_SCHEMA_VERSION = 1
HANDOFF_FILENAME = "codex-handoff.json"
MIN_POLL_SECONDS = 10
MAX_POLL_SECONDS = 60
MIN_WAIT_SECONDS = 120
MAX_WAIT_SECONDS = 600


@dataclass(frozen=True)
class CodexHandoff:
    event_id: str
    problem_key: str
    requested_at: float
    next_poll_at: float
    deadline_at: float
    status: str
    reply: str | None = None
    ready_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": HANDOFF_SCHEMA_VERSION,
            "event_id": self.event_id,
            "problem_key": self.problem_key,
            "requested_at": self.requested_at,
            "next_poll_at": self.next_poll_at,
            "deadline_at": self.deadline_at,
            "status": self.status,
            "reply": self.reply,
            "ready_at": self.ready_at,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> CodexHandoff:
        if int(raw.get("schema_version") or 0) != HANDOFF_SCHEMA_VERSION:
            raise RuntimeError("unsupported Codex handoff schema")
        reply = raw.get("reply")
        if reply is not None and not isinstance(reply, str):
            raise RuntimeError("invalid Codex handoff reply")
        return cls(
            event_id=str(raw["event_id"]),
            problem_key=str(raw["problem_key"]),
            requested_at=float(raw["requested_at"]),
            next_poll_at=float(raw["next_poll_at"]),
            deadline_at=float(raw["deadline_at"]),
            status=str(raw["status"]),
            reply=reply,
            ready_at=float(raw["ready_at"]) if raw.get("ready_at") is not None else None,
        )


def _path(store: SessionStore) -> Path:
    return store.dir / HANDOFF_FILENAME


def _load_raw(store: SessionStore) -> CodexHandoff | None:
    path = _path(store)
    if not path.exists():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise RuntimeError("Codex handoff must be one JSON object")
    return CodexHandoff.from_dict(raw)


def _save(store: SessionStore, handoff: CodexHandoff) -> None:
    path = _path(store)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(handoff.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def load_codex_handoff(store: SessionStore) -> CodexHandoff | None:
    return _load_raw(store)


def clear_codex_handoff(store: SessionStore) -> None:
    _path(store).unlink(missing_ok=True)


def _poll_delay(schedule: ScheduleSpec) -> int:
    interval = schedule.current_interval_sec or schedule.initial_interval_sec
    return max(MIN_POLL_SECONDS, min(MAX_POLL_SECONDS, int(interval / 2)))


def _wait_deadline(schedule: ScheduleSpec) -> int:
    interval = schedule.current_interval_sec or schedule.initial_interval_sec
    return max(MIN_WAIT_SECONDS, min(MAX_WAIT_SECONDS, int(interval * 2)))


def begin_codex_handoff(
    store: SessionStore,
    *,
    event_id: str,
    problem_key: str,
    now: float | None = None,
) -> CodexHandoff:
    current = _load_raw(store)
    if current is not None:
        if current.event_id != event_id or current.problem_key != problem_key:
            raise RuntimeError("Patrol already has a different Codex handoff pending")
        return current
    started = time.time() if now is None else float(now)
    schedule = store.load_schedule()
    poll_delay = _poll_delay(schedule)
    handoff = CodexHandoff(
        event_id=event_id,
        problem_key=problem_key,
        requested_at=started,
        next_poll_at=started + poll_delay,
        deadline_at=started + _wait_deadline(schedule),
        status="awaiting",
    )
    _save(store, handoff)
    return handoff


def _ready_handoff(store: SessionStore, handoff: CodexHandoff) -> CodexHandoff:
    if handoff.reply is None:
        raise RuntimeError("ready Codex handoff is missing its reply")
    # A crash after persisting the reply but before the outbox acknowledgement is
    # harmless: acknowledgement is idempotent and is retried on the next tick.
    NotificationOutbox(store).ack_reply(handoff.event_id)
    return handoff


def poll_codex_handoff(
    store: SessionStore,
    *,
    now: float | None = None,
) -> CodexHandoff | None:
    """Refresh Patrol's pending handoff before any normal Skill work."""

    handoff = _load_raw(store)
    if handoff is None:
        return None
    current_time = time.time() if now is None else float(now)
    if handoff.status == "ready":
        return _ready_handoff(store, handoff)
    if handoff.status != "awaiting":
        return handoff

    outbox = NotificationOutbox(store)
    reply = outbox.peek_reply(handoff.event_id)
    if reply is not None:
        ready = CodexHandoff(
            **{
                **handoff.__dict__,
                "status": "ready",
                "reply": reply.text,
                "ready_at": current_time,
            }
        )
        # Persist the reply before acknowledging the Bridge response. This keeps
        # a reply recoverable if Patrol exits between these two filesystem writes.
        _save(store, ready)
        outbox.ack_reply(handoff.event_id)
        return ready
    if current_time >= handoff.deadline_at:
        expired = CodexHandoff(**{**handoff.__dict__, "status": "expired"})
        _save(store, expired)
        return expired
    if current_time >= handoff.next_poll_at:
        schedule = store.load_schedule()
        refreshed = CodexHandoff(
            **{
                **handoff.__dict__,
                "next_poll_at": current_time + _poll_delay(schedule),
            }
        )
        _save(store, refreshed)
        return refreshed
    return handoff


def handoff_reply(store: SessionStore) -> str | None:
    handoff = _load_raw(store)
    if handoff is None or handoff.status != "ready" or handoff.reply is None:
        return None
    return handoff.reply


def next_codex_wake(store: SessionStore) -> float | None:
    handoff = _load_raw(store)
    if handoff is None or handoff.status != "awaiting":
        return None
    return min(handoff.next_poll_at, handoff.deadline_at)


def constrain_next_wake(store: SessionStore, schedule: ScheduleSpec) -> ScheduleSpec:
    """Keep a Codex poll earlier than the ordinary Patrol schedule."""

    wake_at = next_codex_wake(store)
    if wake_at is not None and (schedule.next_wake_at is None or wake_at < schedule.next_wake_at):
        schedule.next_wake_at = wake_at
        store.save_schedule(schedule)
    return schedule
