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
BUDGET_STOP_REASONS = frozenset({"max_wakeups", "max_wall_hours"})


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


def apply_skill_notify_enrichment(store: SessionStore, payload: dict[str, Any]) -> dict[str, Any]:
    """Merge per-skill notify enrichments (experiment metrics, etc.)."""
    plan = store.load_plan()
    if plan is None or not plan.skills:
        return payload
    from patrol.skills import get_skill

    facts: list[dict[str, str]] = []
    bits: list[str] = []
    for ref in plan.skills:
        try:
            skill = get_skill(ref.name)
        except Exception:  # noqa: BLE001 — unknown skill name should not block notify
            continue
        enrich = getattr(skill, "enrich_notify", None)
        if not callable(enrich):
            continue
        try:
            extra = enrich(store, ref, payload) or {}
        except Exception:  # noqa: BLE001 — skill bugs must not block mentor notify
            continue
        if not isinstance(extra, dict):
            continue
        for fact in extra.get("facts") or []:
            if isinstance(fact, dict) and fact.get("name") and fact.get("value") is not None:
                facts.append({"name": str(fact["name"]), "value": str(fact["value"])})
        for bit in extra.get("summary_bits") or []:
            s = str(bit).strip()
            if s:
                bits.append(s)
        for key, value in extra.items():
            if key in ("facts", "summary_bits"):
                continue
            payload[key] = value
    if facts:
        payload["notify_facts"] = facts
    if bits:
        kind = str(payload.get("kind") or "notify")
        tail = (
            f"runs={payload.get('total_runs', '?')} "
            f"active={len(payload.get('active_run_ids') or [])} "
            f"status={payload.get('session_status') or '?'}"
        )
        payload["summary"] = f"patrol · {kind}: " + " · ".join(bits + [tail])
    return payload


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
    return apply_skill_notify_enrichment(store, payload)


def _post_webhook(url: str, payload: dict[str, Any], *, channel: str = "webhook") -> dict[str, Any]:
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
                "channel": channel,
                "status": getattr(resp, "status", None),
                "body": body.decode("utf-8", errors="replace"),
            }
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read()[:300].decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
        return {
            "ok": False,
            "channel": channel,
            "error": f"HTTP {exc.code}: {exc.reason}" + (f" — {err_body}" if err_body else ""),
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "channel": channel, "error": str(exc)}


def _teams_facts(payload: dict[str, Any]) -> list[dict[str, str]]:
    """Compact fact rows for Teams cards (skill facts first, then session basics)."""
    sid = payload.get("session_id") or "-"
    ts = str(payload.get("ts_cst") or "-")
    status = str(payload.get("session_status") or "-")
    runs = str(payload.get("total_runs", "-"))
    active = str(len(payload.get("active_run_ids") or []))
    facts: list[dict[str, str]] = []
    for fact in payload.get("notify_facts") or []:
        if isinstance(fact, dict) and fact.get("name") is not None and fact.get("value") is not None:
            facts.append({"name": str(fact["name"]), "value": str(fact["value"])})
    facts.extend(
        [
            {"name": "Session", "value": str(sid)},
            {"name": "Status", "value": status},
            {"name": "Runs", "value": f"{runs} (active {active})"},
            {"name": "Time", "value": ts},
        ]
    )
    reason = payload.get("stopped_reason")
    if reason:
        facts.append({"name": "Reason", "value": str(reason)})
    return facts


def teams_webhook_body(payload: dict[str, Any]) -> dict[str, Any]:
    """Build a Microsoft Teams / Power Automate webhook body.

    Formats (``PATROL_NOTIFY_TEAMS_FORMAT``):

    - ``adaptive`` (default): ``type=message`` + Adaptive Card — required by many
      Teams *Send webhook to chat/channel* Workflow templates
    - ``text``: ``{"text": "..."}`` — some Workflows with Parse JSON on ``text``
    - ``messagecard``: classic Connector MessageCard
    """
    kind = str(payload.get("kind") or "notify")
    summary = str(payload.get("summary") or f"patrol {kind}")
    facts = _teams_facts(payload)
    fmt = env_get_str("PATROL_NOTIFY_TEAMS_FORMAT", "adaptive").strip().lower()
    title = f"patrol · {kind}"
    text = f"{title}\n{summary}"

    if fmt in ("text", "plain"):
        return {"text": text}

    if fmt in ("messagecard", "card", "connector"):
        return {
            "@type": "MessageCard",
            "@context": "https://schema.org/extensions",
            "summary": summary[:120],
            "themeColor": "0078D4",
            "title": title,
            "sections": [
                {
                    "facts": facts,
                    "text": summary,
                }
            ],
        }

    # Default: Adaptive Card envelope (Teams "Send webhook alerts to chat/channel")
    # Keep schema close to Microsoft samples: version 1.2, contentUrl null, type=message.
    adaptive_facts = [{"title": f["name"], "value": f["value"]} for f in facts]
    return {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "contentUrl": None,
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.2",
                    "body": [
                        {
                            "type": "TextBlock",
                            "size": "Medium",
                            "weight": "Bolder",
                            "text": title,
                            "wrap": True,
                        },
                        {
                            "type": "TextBlock",
                            "text": summary,
                            "wrap": True,
                        },
                        {
                            "type": "FactSet",
                            "facts": adaptive_facts,
                        },
                    ],
                },
            }
        ],
    }


def _teams_notify(payload: dict[str, Any]) -> dict[str, Any]:
    url = env_get_str("PATROL_NOTIFY_TEAMS_WEBHOOK_URL", "").strip()
    if not url:
        return {
            "ok": False,
            "channel": "teams",
            "skipped": True,
            "reason": "no PATROL_NOTIFY_TEAMS_WEBHOOK_URL",
        }
    body = teams_webhook_body(payload)
    return _post_webhook(url, body, channel="teams")


def _desktop_notify(title: str, body: str) -> dict[str, Any]:
    # Default off: most patrol hosts are headless servers without a notification bus.
    if not env_truthy("PATROL_NOTIFY_DESKTOP", "0"):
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


def _resolve_notify_file() -> Path | None:
    """Server-friendly inbox. Empty → ~/.patrol/notify_inbox.jsonl; '0'/'off' disables."""
    raw = env_get_str("PATROL_NOTIFY_FILE", "").strip()
    if raw.lower() in ("0", "false", "no", "off", "none"):
        return None
    if not raw:
        raw = str(Path.home() / ".patrol" / "notify_inbox.jsonl")
    return Path(raw).expanduser()


def _file_notify(payload: dict[str, Any]) -> dict[str, Any]:
    path = _resolve_notify_file()
    if path is None:
        return {"ok": False, "channel": "file", "skipped": True, "reason": "PATROL_NOTIFY_FILE off"}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
        return {"ok": True, "channel": "file", "path": str(path)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "channel": "file", "error": str(exc)}


def _emit_channels(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Webhook + Teams + file inbox + optional desktop. Safe on headless servers."""
    channels: list[dict[str, Any]] = []
    webhook = env_get_str("PATROL_NOTIFY_WEBHOOK_URL", "").strip()
    if webhook:
        channels.append(_post_webhook(webhook, payload, channel="webhook"))
    else:
        channels.append(
            {"ok": False, "channel": "webhook", "skipped": True, "reason": "no PATROL_NOTIFY_WEBHOOK_URL"}
        )
    channels.append(_teams_notify(payload))
    channels.append(_file_notify(payload))
    title = f"patrol · {payload.get('kind', 'notify')}"
    body = str(payload.get("summary") or payload.get("session_id") or "patrol")[:200]
    channels.append(_desktop_notify(title, body))
    return channels


def dispatch_notify(
    store: SessionStore,
    payload: dict[str, Any] | None = None,
    *,
    force: bool = False,
    mark_sent: bool = True,
) -> dict[str, Any]:
    """Send webhook + file inbox + optional desktop + session jsonl. Idempotent unless force=True."""
    if already_notified(store) and not force:
        return {
            "ok": True,
            "skipped": True,
            "reason": "already_notified",
            "session_id": store.session_id,
            "marker": str(notify_sent_path(store)),
        }

    pl = payload or build_payload(store)
    channels = _emit_channels(pl)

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
    channels = _emit_channels(payload)
    if store is not None:
        _append_notify_log(store, {"ts": now, "ts_cst": payload["ts_cst"], "payload": payload, "channels": channels})
    return {
        "ok": any(c.get("ok") for c in channels) or True,
        "payload": payload,
        "channels": channels,
    }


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


def notify_on_budget_stop(store: SessionStore) -> dict[str, Any] | None:
    """Immediate mentor notify when wakeup/wall budget hits (does not wait for drain)."""
    if not env_truthy("PATROL_NOTIFY_ON_STOP", "1"):
        return {"ok": False, "skipped": True, "reason": "PATROL_NOTIFY_ON_STOP off"}
    meta = store.load_meta()
    if meta is None or meta.status != "stopped":
        return None
    reason = meta.stopped_reason
    if reason not in BUDGET_STOP_REASONS:
        return None
    if already_notified(store):
        return {"ok": True, "skipped": True, "reason": "already_notified"}
    state = refresh_workloads(store)
    payload = build_payload(store, kind=str(reason), state=state)
    return dispatch_notify(store, payload)


def try_notify_if_drained_on_tick(store: SessionStore) -> dict[str, Any] | None:
    """Optional double-check at end of a tick when session already stopped."""
    if not exploration_stopped(store):
        return None
    if already_notified(store):
        return None
    if not is_drained(store):
        return None
    return dispatch_notify(store, build_payload(store))


def notify_after_tick_stop(store: SessionStore) -> dict[str, Any] | None:
    """End-of-tick notify: budget exhaustion fires immediately; otherwise drain-only."""
    meta = store.load_meta()
    if meta and meta.status == "stopped" and meta.stopped_reason in BUDGET_STOP_REASONS:
        return notify_on_budget_stop(store)
    return try_notify_if_drained_on_tick(store)
