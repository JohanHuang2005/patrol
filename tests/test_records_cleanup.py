"""records cleanup dry-run / apply."""

from __future__ import annotations

import json
import time
from pathlib import Path

from patrol.records_cleanup import apply_cleanup, plan_cleanup


def _session(root: Path, name: str, *, status: str, dry: bool = False, age_days: float = 40) -> Path:
    d = root / name
    d.mkdir(parents=True)
    now = time.time() - age_days * 86400
    doc = {
        "session_id": name,
        "records_mode": "normal",
        "status": status,
        "created_at": now,
        "updated_at": now,
        "wakeups": 1,
        "failures": 0,
        "brief": "",
        "intent": {"goal": "t", "success_criteria": "", "notes": "", "proposal_notes": {}, "review_checklist": []},
        "schedule": {},
        "budgets": {},
        "skills": [{"name": "experiment", "config": {"dry_launch": dry}}],
        "draft_spec": {"experiment": {"dry_launch": dry}},
        "spec": {"experiment": {"dry_launch": dry}} if status != "drafting" else {},
        "version": 1,
        "goal": "t",
        "success_criteria": "",
        "notes": "",
    }
    (d / "session.json").write_text(json.dumps(doc), encoding="utf-8")
    import os

    os.utime(d / "session.json", (now, now))
    return d


def test_cleanup_dry_run_skips_running(tmp_path: Path):
    records = tmp_path / "records"
    _session(records, "old-stopped", status="stopped", age_days=40)
    _session(records, "live", status="running", age_days=40)
    plan = plan_cleanup(records, dry_run=True, max_age_days=30)
    assert any("old-stopped" in x for x in plan.remove_sessions)
    assert not any(x.startswith("live ") or x == "live" for x in plan.remove_sessions)
    assert any("skip running: live" in n for n in plan.notes)


def test_cleanup_apply_removes_old(tmp_path: Path):
    records = tmp_path / "records"
    _session(records, "gone", status="stopped", age_days=60)
    _session(records, "keep-running", status="running", age_days=60)
    plan = plan_cleanup(records, dry_run=False, max_age_days=30)
    out = apply_cleanup(records, plan)
    assert out["applied"] is True
    assert not (records / "gone").exists()
    assert (records / "keep-running").exists()
