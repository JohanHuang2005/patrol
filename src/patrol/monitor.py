"""Filesystem signals → run status / metrics."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from patrol.campaign import CampaignSpec, Objective
from patrol.gpu import parse_cuda_visible
from patrol.queue import update_metric
from patrol.state import CampaignState, MetricSnapshot, RunRecord

# CONTRACT status.json + legacy run_state.json sidecar → patrol status
_DONE = frozenset({"done", "completed"})
_FAILED = frozenset({"failed", "aborted", "error"})


def read_metrics_jsonl(run_dir: Path, objective: Objective) -> MetricSnapshot | None:
    path = run_dir / "metrics.jsonl"
    if not path.exists():
        candidates = list(run_dir.rglob("metrics.jsonl"))
        path = candidates[0] if candidates else path
    if not path.exists():
        return None

    primary_key = objective.primary_metric
    best: float | None = None
    final: float | None = None
    step: int | None = None
    last_row: dict[str, Any] | None = None
    mtime = path.stat().st_mtime

    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            last_row = row
            if "step" in row:
                try:
                    step = int(row["step"])
                except (TypeError, ValueError):
                    pass
            val = _extract_metric(row, primary_key)
            if val is None:
                continue
            final = val
            if best is None:
                best = val
            elif objective.higher_is_better:
                best = max(best, val)
            else:
                best = min(best, val)

    return MetricSnapshot(
        step=step,
        primary=final,
        best=best,
        final=final,
        updated_at=mtime,
        source=str(path),
        extras={"last_keys": sorted((last_row or {}).keys())[:20]},
    )


def _extract_metric(row: dict[str, Any], key: str) -> float | None:
    if key in row and isinstance(row[key], (int, float)):
        return float(row[key])
    for k, v in row.items():
        if k == key or k.endswith("/" + key) or k.startswith(key):
            if isinstance(v, (int, float)):
                return float(v)
    return None


def read_result_summary(run_dir: Path, objective: Objective) -> MetricSnapshot | None:
    path = run_dir / "result_summary.json"
    if not path.exists():
        matches = list(run_dir.rglob("result_summary.json"))
        path = matches[0] if matches else path
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    best = data.get("best")
    final = data.get("final")
    if isinstance(best, dict):
        best = best.get(objective.primary_metric) or best.get("value")
    if isinstance(final, dict):
        final = final.get(objective.primary_metric) or final.get("value")
    primary = final if final is not None else best
    try:
        primary_f = float(primary) if primary is not None else None
        best_f = float(best) if best is not None else primary_f
        final_f = float(final) if final is not None else primary_f
    except (TypeError, ValueError):
        primary_f = best_f = final_f = None
    return MetricSnapshot(
        step=None,
        primary=primary_f,
        best=best_f,
        final=final_f,
        updated_at=path.stat().st_mtime,
        source=str(path),
    )


def infer_gpu_from_run_dir(run_dir: Path) -> int | None:
    for name in ("launch_env.sh", "launch_command.sh", "env_info.json"):
        p = run_dir / name
        if not p.exists():
            continue
        if p.suffix == ".json":
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                cvd = data.get("CUDA_VISIBLE_DEVICES") or data.get("cuda_visible_devices")
                if cvd is not None and str(cvd).strip().isdigit():
                    return int(str(cvd).strip())
            except Exception:  # noqa: BLE001
                continue
        else:
            g = parse_cuda_visible(p.read_text(encoding="utf-8", errors="ignore"))
            if g is not None:
                return g
    return None


def process_alive(pid: int | None) -> bool | None:
    if pid is None:
        return None
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def read_sidecar(run_dir: Path) -> dict[str, Any] | None:
    """Prefer CONTRACT status.json; fall back to legacy run_state.json sidecar."""
    for name in ("status.json", "run_state.json"):
        path = run_dir / name
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if isinstance(data, dict):
            return data
    return None


def _sidecar_status(side: dict[str, Any] | None) -> str | None:
    if not side:
        return None
    raw = side.get("status")
    return str(raw).lower() if raw is not None else None


def _train_log_tail(run_dir: Path) -> str:
    log = run_dir / "train.log"
    if not log.exists():
        logs = list(run_dir.rglob("*.train.log")) + list(run_dir.rglob("train.log"))
        log = logs[0] if logs else log
    if not log.exists():
        return ""
    try:
        return log.read_text(encoding="utf-8", errors="ignore")[-8000:]
    except OSError:
        return ""


def suggests_done(run_dir: Path) -> bool:
    st = _sidecar_status(read_sidecar(run_dir))
    if st in _DONE:
        return True
    text = _train_log_tail(run_dir)
    if not text:
        return False
    if "EXIT_CODE=0" in text:
        return True
    return any(m in text for m in ("Training complete", "training finished", "Job finished"))


def suggests_failed(run_dir: Path) -> bool:
    st = _sidecar_status(read_sidecar(run_dir))
    if st in _FAILED:
        return True
    text = _train_log_tail(run_dir)
    if not text:
        return False
    if "EXIT_CODE=0" in text:
        return False
    if "EXIT_CODE=" in text:
        return True
    return any(m in text for m in ("Traceback (most recent call last)", "CUDA out of memory", "RuntimeError"))


# Back-compat aliases used by older call sites / tests
def read_status_json(run_dir: Path) -> dict[str, Any] | None:
    return read_sidecar(run_dir)


def train_log_suggests_done(run_dir: Path) -> bool:
    return suggests_done(run_dir)


def train_log_suggests_failed(run_dir: Path) -> bool:
    return suggests_failed(run_dir)


def _activity_mtime(run_dir: Path) -> float | None:
    """Latest mtime among train.log / metrics / status sidecars (process liveness proxy)."""
    latest: float | None = None
    for name in ("train.log", "metrics.jsonl", "status.json", "run_state.json", "result_summary.json"):
        path = run_dir / name
        if not path.exists():
            continue
        try:
            mt = path.stat().st_mtime
        except OSError:
            continue
        latest = mt if latest is None else max(latest, mt)
    if latest is not None:
        return latest
    # Fall back to any nested train.log / metrics.jsonl
    for pattern in ("**/train.log", "**/metrics.jsonl"):
        for path in run_dir.glob(pattern):
            try:
                mt = path.stat().st_mtime
            except OSError:
                continue
            latest = mt if latest is None else max(latest, mt)
    return latest


def _should_mark_stalled(
    *,
    metric_age: float,
    activity_age: float | None,
    alive: bool | None,
    stall_sec: float,
) -> bool:
    """Stall only when metrics AND filesystem activity are both stale.

    - False positive fix: long epochs with no new metric rows but live train.log → not stalled.
    - False negative fix: process still listed alive but log+metrics frozen → stalled (hung).
    - Unknown pid: treat like hung only when activity is also stale for stall_sec.
    """
    if metric_age < stall_sec:
        return False
    # Recent log/status writes prove the job is still making progress.
    if activity_age is not None and activity_age < stall_sec:
        return False
    # Alive-or-unknown with no FS activity for stall_sec → hung / abandoned.
    if alive is True or alive is None:
        return True
    # alive is False is handled earlier as done/failed; keep defensive True.
    return True


def classify_run(
    rec: RunRecord,
    *,
    spec: CampaignSpec,
    now: float | None = None,
    resolve_run_dir=None,
) -> str:
    """Update rec status from filesystem signals; return trigger name or ''."""
    now = now or time.time()
    if rec.status == "queued":
        return ""

    if not rec.run_dir and resolve_run_dir is not None:
        healed = resolve_run_dir(rec)
        if healed:
            rec.run_dir = healed
            rec.updated_at = now

    if not rec.run_dir:
        return ""

    run_dir = Path(rec.run_dir)
    snap = read_metrics_jsonl(run_dir, spec.objective) or read_result_summary(run_dir, spec.objective)
    if snap:
        update_metric(rec, snap, higher_is_better=spec.objective.higher_is_better)

    if rec.gpu is None:
        rec.gpu = infer_gpu_from_run_dir(run_dir)

    side = read_sidecar(run_dir)
    if side and side.get("pid") is not None and rec.pid is None:
        try:
            rec.pid = int(side["pid"])
        except (TypeError, ValueError):
            pass

    failed = suggests_failed(run_dir)
    done = suggests_done(run_dir)
    alive = process_alive(rec.pid)
    activity_mtime = _activity_mtime(run_dir)
    activity_age = (now - activity_mtime) if activity_mtime is not None else None

    if failed and rec.status not in ("failed",):
        rec.status = "failed"
        rec.terminal_reason = "sidecar_or_log_failure"
        rec.next_action = "explore"
        rec.mark_finished(now)
        return "failed"

    if done and rec.status not in ("done", "failed"):
        rec.status = "done"
        rec.terminal_reason = "sidecar_or_log_done"
        rec.next_action = "explore"
        rec.mark_finished(now)
        return "run_finished"

    last_m = rec.last_metric_at or (snap.updated_at if snap else rec.updated_at)
    metric_age = now - float(last_m)
    if alive is False and rec.status in ("running", "quiet"):
        if snap and snap.primary is not None:
            rec.status = "done"
            rec.terminal_reason = "process_exited"
            rec.next_action = "explore"
            rec.mark_finished(now)
            return "run_finished"
        rec.status = "failed"
        rec.terminal_reason = "process_dead"
        rec.next_action = "explore"
        rec.mark_finished(now)
        return "failed"

    if rec.status in ("running", "quiet") and _should_mark_stalled(
        metric_age=metric_age,
        activity_age=activity_age,
        alive=alive,
        stall_sec=float(spec.explore.stall_sec),
    ):
        rec.status = "stalled"
        act = f"{int(activity_age)}s" if activity_age is not None else "none"
        rec.terminal_reason = f"no_metric_update_{int(metric_age)}s_no_fs_activity_{act}"
        rec.next_action = "explore"
        rec.mark_finished(now)
        return "stalled"

    if rec.status == "running" and metric_age >= spec.explore.quiet_sec:
        rec.status = "quiet"
        rec.next_action = "watch"
        return ""

    if rec.status == "quiet" and metric_age < spec.explore.quiet_sec:
        rec.status = "running"

    # Recover from a previous false stall when activity resumes.
    if rec.status == "stalled" and activity_age is not None and activity_age < spec.explore.quiet_sec:
        rec.status = "running"
        rec.terminal_reason = None
        rec.next_action = "monitor"

    if rec.status in ("quiet", "running") and _is_plateau(rec, spec):
        return "plateau"

    return ""


def _is_plateau(rec: RunRecord, spec: CampaignSpec) -> bool:
    if rec.trend != "flat":
        return False
    if not rec.last_metric_at:
        return False
    return (time.time() - rec.last_metric_at) >= spec.explore.quiet_sec


def refresh_all(
    state: CampaignState,
    spec: CampaignSpec,
    *,
    resolve_run_dir=None,
) -> list[tuple[str, str]]:
    """Returns list of (run_id, trigger)."""
    triggers: list[tuple[str, str]] = []
    for rid, rec in list(state.runs.items()):
        trig = classify_run(rec, spec=spec, resolve_run_dir=resolve_run_dir)
        if trig:
            triggers.append((rid, trig))
    return triggers
