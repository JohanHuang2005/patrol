"""Tests for monitor.classify_run."""

from __future__ import annotations

import os
import time
from pathlib import Path

from patrol.campaign import CampaignSpec, ExploreConfig, Objective
from patrol.monitor import classify_run, read_metrics_jsonl
from patrol.state import RunRecord


def _spec() -> CampaignSpec:
    return CampaignSpec(
        name="t",
        objective=Objective(primary_metric="score", higher_is_better=True),
        explore=ExploreConfig(quiet_sec=10, stall_sec=30),
    )


def _touch_old(path: Path, age_sec: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("", encoding="utf-8")
    old = time.time() - age_sec
    os.utime(path, (old, old))


def test_read_metrics_jsonl(tmp_path: Path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    metrics = run_dir / "metrics.jsonl"
    metrics.write_text('{"step": 1, "score": 0.5}\n{"step": 2, "score": 0.7}\n', encoding="utf-8")
    snap = read_metrics_jsonl(run_dir, _spec().objective)
    assert snap is not None
    assert snap.best == 0.7
    assert snap.primary == 0.7


def test_classify_run_done(tmp_path: Path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "train.log").write_text("training\nEXIT_CODE=0\n", encoding="utf-8")
    (run_dir / "metrics.jsonl").write_text('{"step": 1, "score": 0.9}\n', encoding="utf-8")
    rec = RunRecord(run_id="r1", status="running", label="r1", run_dir=str(run_dir))
    trig = classify_run(rec, spec=_spec())
    assert trig == "run_finished"
    assert rec.status == "done"


def test_classify_run_failed(tmp_path: Path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "train.log").write_text("Traceback (most recent call last)\n", encoding="utf-8")
    rec = RunRecord(run_id="r1", status="running", label="r1", run_dir=str(run_dir))
    trig = classify_run(rec, spec=_spec())
    assert trig == "failed"
    assert rec.status == "failed"


def test_classify_run_stalled_when_metrics_and_log_frozen(tmp_path: Path):
    """True hang: no metric rows and no filesystem activity for stall_sec."""
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    metrics = run_dir / "metrics.jsonl"
    metrics.write_text('{"step": 1, "score": 0.1}\n', encoding="utf-8")
    log = run_dir / "train.log"
    log.write_text("epoch 1\n", encoding="utf-8")
    _touch_old(metrics, 100)
    _touch_old(log, 100)
    old = time.time() - 100
    rec = RunRecord(
        run_id="r1",
        status="running",
        label="r1",
        run_dir=str(run_dir),
        last_metric_at=old,
        updated_at=old,
        pid=None,
    )
    trig = classify_run(rec, spec=_spec(), now=time.time())
    if rec.status == "quiet":
        trig = classify_run(rec, spec=_spec(), now=time.time())
    assert trig == "stalled"
    assert rec.status == "stalled"


def test_classify_run_not_stalled_when_log_still_active(tmp_path: Path):
    """Long epoch without new metrics but train.log still writing → quiet, not stalled."""
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    metrics = run_dir / "metrics.jsonl"
    metrics.write_text('{"step": 1, "score": 0.1}\n', encoding="utf-8")
    _touch_old(metrics, 100)
    log = run_dir / "train.log"
    log.write_text("still training...\n", encoding="utf-8")  # fresh mtime
    old = time.time() - 100
    rec = RunRecord(
        run_id="r1",
        status="running",
        label="r1",
        run_dir=str(run_dir),
        last_metric_at=old,
        updated_at=old,
        pid=os.getpid(),  # alive
    )
    trig = classify_run(rec, spec=_spec(), now=time.time())
    assert trig != "stalled"
    assert rec.status in ("running", "quiet")


def test_classify_run_recovers_from_false_stall(tmp_path: Path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "metrics.jsonl").write_text('{"step": 2, "score": 0.5}\n', encoding="utf-8")
    (run_dir / "train.log").write_text("resumed\n", encoding="utf-8")
    rec = RunRecord(
        run_id="r1",
        status="stalled",
        label="r1",
        run_dir=str(run_dir),
        last_metric_at=time.time(),
        terminal_reason="no_metric_update_999s_no_fs_activity_999s",
        next_action="explore",
        pid=os.getpid(),
    )
    classify_run(rec, spec=_spec(), now=time.time())
    assert rec.status == "running"
    assert rec.next_action == "monitor"
