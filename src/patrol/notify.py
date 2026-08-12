"""Session drain detection and mentor notifications (webhook / desktop / records)."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from patrol.env import env_get_str, env_truthy
from patrol.session import SessionStore
from patrol.state import CampaignState, RunRecord, StateStore
from patrol.timefmt import format_cst

_ACTIVE = frozenset({"running", "quiet"})
_SENT_MARKER = "notify_sent.json"
_NOTIFY_LOG = "notify.jsonl"
_WATCH_PID = "notify.pid"


def workloads_active(state: CampaignState | None) -> list[RunRecord]:
    if state is None:
        return []
    return [r for r in state.runs.values() if r.status in _ACTIVE]


def exploration_stopped(store: SessionStore) -> bool:
    if (store.dir / "STOP").exists():
        return True
    meta = store.load_meta()
    return bool(meta and meta.status == "stopped")


def load_campaign_state(store: SessionStore) -> CampaignState | None:
    return StateStore(store.runtime_path).load()


def refresh_workloads(store: SessionStore) -> CampaignState | None:
    """Refresh run statuses without launching new jobs (post-stop safe)."""
    try:
        from patrol.monitor import refresh_all
        from patrol.session_engine import engine_for_session

        engine = engine_for_session(store)
        state = engine.load_or_init()
        refresh_all(state, engine.spec, resolve_run_dir=engine._resolve_run_dir)
        engine.store.save(state)
        return state
    except Exception:  # noqa: BLE001 — download-only / missing campaign / IO
        return load_campaign_state(store)


def is_drained(store: SessionStore, *, state: CampaignState | None = None) -> bool:
    if not exploration_stopped(store):
        return False
    st = state if state is not None else load_campaign_state(store)
    if st is None or not st.runs:
        return False
    return not workloads_active(st)


def notify_sent_path(store: SessionStore) -> Path:
    return store.dir / _SENT_MARKER


def already_notified(store: SessionStore) -> bool:
    return notify_sent_path(store).exists()


def _append_notify_log(store: SessionStore, row: dict[str, Any]) -> None:
    path = store.dir / _NOTIFY_LOG
    store.ensure()
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def build_payload(
    store: SessionStore,
    *,
    kind: str = "workloads_drained",
    state: CampaignState | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    st = state if state is not None else load_campaign_state(store)
    meta = store.load_meta()
    runs = list((st.runs if st else {}).values())
    counts: dict[str, int] = {}
    for r in runs:
        counts[r.status] = counts.get(r.status, 0) + 1
    active = workloads_active(st)
    now = time.time()
    payload: dict[str, Any] = {
        "kind": kind,
        "session_id": store.session_id,
        "ts": now,
        "ts_cst": format_cst(now),
        "session_status": meta.status if meta else None,
        "stopped_reason": meta.stopped_reason if meta else None,
        "drained": is_drained(store, state=st),
        "active_run_ids": [r.run_id for r in active],
        "run_counts": counts,
        "total_runs": len(runs),
        "report_md": str(store.report_path) if store.report_path.exists() else None,
        "records_dir": str(store.dir),
        "summary": (
            f"patrol session {store.session_id}: {kind}; "
            f"runs={len(runs)} active={len(active)} status={meta.status if meta else '?'}"
        ),
    }
    if extra:
        payload.update(extra)
    return payload


def _post_webhook(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": "patrol-notify/3.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read()[:500]
            return {
                "ok": True,
                "channel": "webhook",
                "status": getattr(resp, "status", None),
                "body": body.decode("utf-8", errors="replace"),
            }
    except urllib.error.HTTPError as exc:
        return {"ok": False, "channel": "webhook", "error": f"HTTP {exc.code}: {exc.reason}"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "channel": "webhook", "error": str(exc)}


def _desktop_notify(title: str, body: str) -> dict[str, Any]:
    if not env_truthy("PATROL_NOTIFY_DESKTOP", "1"):
        return {"ok": False, "channel": "desktop", "skipped": True, "reason": "PATROL_NOTIFY_DESKTOP off"}
    try:
        proc = subprocess.run(
            ["notify-send", "--app-name=patrol", title, body],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode == 0:
            return {"ok": True, "channel": "desktop"}
        return {
            "ok": False,
            "channel": "desktop",
            "error": (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[:300],
        }
    except FileNotFoundError:
        return {"ok": False, "channel": "desktop", "error": "notify-send not found"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "channel": "desktop", "error": str(exc)}


def dispatch_notify(
    store: SessionStore,
    payload: dict[str, Any] | None = None,
    *,
    force: bool = False,
    mark_sent: bool = True,
) -> dict[str, Any]:
    """Send webhook + desktop + jsonl. Idempotent unless force=True."""
    if already_notified(store) and not force:
        return {
            "ok": True,
            "skipped": True,
            "reason": "already_notified",
            "session_id": store.session_id,
            "marker": str(notify_sent_path(store)),
        }

    pl = payload or build_payload(store)
    channels: list[dict[str, Any]] = []

    webhook = env_get_str("PATROL_NOTIFY_WEBHOOK_URL", "").strip()
    if webhook:
        channels.append(_post_webhook(webhook, pl))
    else:
        channels.append({"ok": False, "channel": "webhook", "skipped": True, "reason": "no PATROL_NOTIFY_WEBHOOK_URL"})

    title = f"patrol · {pl.get('kind', 'notify')}"
    body = str(pl.get("summary") or store.session_id)[:200]
    channels.append(_desktop_notify(title, body))

    log_row = {"ts": pl.get("ts"), "ts_cst": pl.get("ts_cst"), "payload": pl, "channels": channels}
    _append_notify_log(store, log_row)

    any_ok = any(c.get("ok") for c in channels) or True  # records log always counts as delivered
    if mark_sent:
        marker = {
            "ts": pl.get("ts"),
            "ts_cst": pl.get("ts_cst"),
            "kind": pl.get("kind"),
            "session_id": store.session_id,
            "channels": channels,
        }
        notify_sent_path(store).write_text(json.dumps(marker, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "ok": bool(any_ok),
        "session_id": store.session_id,
        "payload": pl,
        "channels": channels,
        "marker": str(notify_sent_path(store)) if mark_sent else None,
    }


def notify_status(store: SessionStore, *, refresh: bool = False) -> dict[str, Any]:
    state = refresh_workloads(store) if refresh else load_campaign_state(store)
    active = workloads_active(state)
    sent = None
    if already_notified(store):
        try:
            sent = json.loads(notify_sent_path(store).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            sent = {"path": str(notify_sent_path(store))}
    return {
        "session_id": store.session_id,
        "exploration_stopped": exploration_stopped(store),
        "drained": is_drained(store, state=state),
        "active_runs": [
            {"run_id": r.run_id, "status": r.status, "label": r.label} for r in active
        ],
        "total_runs": len(state.runs) if state else 0,
        "already_notified": already_notified(store),
        "notify_sent": sent,
        "watch_pid": _read_watch_pid(store),
    }


def notify_test(store: SessionStore | None = None, *, message: str = "") -> dict[str, Any]:
    """Fire an immediate test notification (does not require drain; does not set session marker unless store given with force)."""
    now = time.time()
    payload: dict[str, Any] = {
        "kind": "notify_test",
        "session_id": store.session_id if store else None,
        "ts": now,
        "ts_cst": format_cst(now),
        "summary": message
        or f"patrol notify test{(' · ' + store.session_id) if store else ''}",
    }
    channels: list[dict[str, Any]] = []
    webhook = env_get_str("PATROL_NOTIFY_WEBHOOK_URL", "").strip()
    if webhook:
        channels.append(_post_webhook(webhook, payload))
    else:
        channels.append({"ok": False, "channel": "webhook", "skipped": True, "reason": "no PATROL_NOTIFY_WEBHOOK_URL"})
    channels.append(_desktop_notify("patrol · notify_test", str(payload["summary"])[:200]))
    if store is not None:
        _append_notify_log(store, {"ts": now, "ts_cst": payload["ts_cst"], "payload": payload, "channels": channels})
    return {"ok": any(c.get("ok") for c in channels) or any(c.get("skipped") for c in channels), "payload": payload, "channels": channels}


def notify_send_if_drained(store: SessionStore, *, force: bool = False, refresh: bool = True) -> dict[str, Any]:
    state = refresh_workloads(store) if refresh else load_campaign_state(store)
    if not is_drained(store, state=state):
        return {
            "ok": False,
            "sent": False,
            "reason": "not_drained",
            "status": notify_status(store, refresh=False),
        }
    payload = build_payload(store, state=state)
    out = dispatch_notify(store, payload, force=force)
    return {"ok": True, "sent": not out.get("skipped"), **out}


def _read_watch_pid(store: SessionStore) -> int | None:
    path = store.dir / _WATCH_PID
    if not path.exists():
        return None
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (ValueError, OSError):
        return None


def _write_watch_pid(store: SessionStore, pid: int) -> None:
    (store.dir / _WATCH_PID).write_text(str(pid), encoding="utf-8")


def _clear_watch_pid(store: SessionStore) -> None:
    path = store.dir / _WATCH_PID
    if path.exists():
        path.unlink(missing_ok=True)


def watch_until_drained(
    store: SessionStore,
    *,
    poll_sec: float | None = None,
    timeout_sec: float | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Poll until drained (or timeout), then dispatch notify once."""
    poll = float(poll_sec if poll_sec is not None else env_get_str("PATROL_NOTIFY_POLL_SEC", "15") or "15")
    poll = max(1.0, poll)
    deadline = (time.time() + float(timeout_sec)) if timeout_sec else None
    _write_watch_pid(store, os.getpid())
    try:
        while True:
            state = refresh_workloads(store)
            if is_drained(store, state=state):
                out = dispatch_notify(store, build_payload(store, state=state), force=force)
                return {"ok": True, "drained": True, **out}
            if deadline is not None and time.time() >= deadline:
                return {
                    "ok": False,
                    "drained": False,
                    "reason": "timeout",
                    "status": notify_status(store, refresh=False),
                }
            time.sleep(poll)
    finally:
        if _read_watch_pid(store) == os.getpid():
            _clear_watch_pid(store)


def start_watch_background(store: SessionStore, *, poll_sec: float | None = None) -> dict[str, Any]:
    """Spawn detached `patrol notify watch` for this session."""
    existing = _read_watch_pid(store)
    if existing is not None:
        try:
            os.kill(existing, 0)
            return {
                "ok": True,
                "already_running": True,
                "pid": existing,
                "session_id": store.session_id,
            }
        except OSError:
            _clear_watch_pid(store)

    root = store.root
    py = sys.executable
    log = store.dir / "notify_watch.log"
    cmd = [
        py,
        "-m",
        "patrol.cli",
        "notify",
        "watch",
        "--session",
        store.session_id,
    ]
    if poll_sec is not None:
        cmd.extend(["--poll-sec", str(poll_sec)])
    env = {
        **os.environ,
        "PYTHONPATH": str(root / "src")
        + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""),
    }
    with log.open("a", encoding="utf-8") as fh:
        proc = subprocess.Popen(
            cmd,
            cwd=str(root),
            env=env,
            stdout=fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    _write_watch_pid(store, proc.pid)
    return {
        "ok": True,
        "already_running": False,
        "pid": proc.pid,
        "session_id": store.session_id,
        "log": str(log),
    }


def maybe_start_watch_after_stop(store: SessionStore) -> dict[str, Any] | None:
    """Hook for supervise/run stop — start background drain watcher when enabled."""
    if not env_truthy("PATROL_NOTIFY_ON_STOP", "1"):
        return {"ok": False, "skipped": True, "reason": "PATROL_NOTIFY_ON_STOP off"}
    if already_notified(store):
        return {"ok": True, "skipped": True, "reason": "already_notified"}
    # If already drained, send immediately without spawning a long watcher.
    state = refresh_workloads(store)
    if is_drained(store, state=state):
        return notify_send_if_drained(store, refresh=False)
    return start_watch_background(store)


def try_notify_if_drained_on_tick(store: SessionStore) -> dict[str, Any] | None:
    """Optional double-check at end of a tick when session already stopped."""
    if not exploration_stopped(store):
        return None
    if already_notified(store):
        return None
    if not is_drained(store):
        return None
    return dispatch_notify(store, build_payload(store))
