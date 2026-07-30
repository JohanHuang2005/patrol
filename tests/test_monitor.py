"""Tests for monitor.classify_run."""

from __future__ import annotations

import json
import time
from pathlib import Path

from aea.campaign import CampaignSpec, ExploreConfig, Objective
from aea.monitor import classify_run, read_metrics_jsonl
from aea.state import RunRecord


def _spec() -> CampaignSpec:
    return CampaignSpec(
        name="t",
        objective=Objective(primary_metric="score", higher_is_better=True),
        explore=ExploreConfig(quiet_sec=10, stall_sec=30),
    )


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


def test_classify_run_stalled(tmp_path: Path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    old = time.time() - 100
    metrics = run_dir / "metrics.jsonl"
    metrics.write_text('{"step": 1, "score": 0.1}\n', encoding="utf-8")
    import os

    os.utime(metrics, (old, old))
    rec = RunRecord(
        run_id="r1",
        status="running",
        label="r1",
        run_dir=str(run_dir),
        last_metric_at=old,
        updated_at=old,
    )
    trig = classify_run(rec, spec=_spec(), now=time.time())
    if rec.status == "quiet":
        trig = classify_run(rec, spec=_spec(), now=time.time())
    assert trig == "stalled"
    assert rec.status == "stalled"
