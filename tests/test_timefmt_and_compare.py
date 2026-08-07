"""Beijing time formatting and run comparison table."""

from __future__ import annotations

import time
from pathlib import Path

from patrol.campaign import Objective
from patrol.run_compare import build_run_comparison, render_comparison_markdown
from patrol.state import CampaignState, MetricSnapshot, RunRecord
from patrol.timefmt import format_cst, format_iso_cst


def test_format_cst_contains_timezone_label():
    s = format_cst(0)
    assert "CST" in s or "+08" in format_iso_cst(0)
    assert "1970" in s or "1970" in format_iso_cst(0)


def test_run_comparison_table(tmp_path: Path):
    state = CampaignState(name="t", started_at=time.time())
    r0_dir = tmp_path / "r0"
    r1_dir = tmp_path / "r1"
    r0_dir.mkdir()
    r1_dir.mkdir()
    (r0_dir / "metrics.jsonl").write_text(
        '{"step":1,"score":0.5,"train_loss":1.2}\n{"step":2,"score":0.8,"train_loss":0.9}\n',
        encoding="utf-8",
    )
    (r1_dir / "metrics.jsonl").write_text(
        '{"step":1,"score":0.6,"train_loss":1.0}\n{"step":2,"score":0.7,"train_loss":0.8}\n',
        encoding="utf-8",
    )
    t0 = time.time() - 100
    t1 = time.time() - 50
    state.runs["r0"] = RunRecord(
        run_id="r0",
        status="done",
        label="baseline",
        run_dir=str(r0_dir),
        created_at=t0,
        started_at=t0,
        finished_at=t0 + 10,
        started_at_cst=format_cst(t0),
        finished_at_cst=format_cst(t0 + 10),
        metric=MetricSnapshot(
            step=2, primary=0.8, best=0.8, final=0.8, updated_at=t0, source="m"
        ),
        launch={"overrides": []},
    )
    state.runs["r1"] = RunRecord(
        run_id="r1",
        status="done",
        label="explore",
        run_dir=str(r1_dir),
        created_at=t1,
        started_at=t1,
        finished_at=t1 + 10,
        started_at_cst=format_cst(t1),
        finished_at_cst=format_cst(t1 + 10),
        explored_from="r0",
        metric=MetricSnapshot(
            step=2, primary=0.7, best=0.7, final=0.7, updated_at=t1, source="m"
        ),
        launch={"overrides": ["lr=0.001"]},
    )
    compare = build_run_comparison(
        state, objective=Objective(primary_metric="score", higher_is_better=True)
    )
    md = render_comparison_markdown(compare)
    assert "Run comparison" in md
    assert "r0" in md and "r1" in md
    assert "score_best" in md
    assert compare["rows"][0]["is_baseline"] is True
    assert compare["rows"][1]["delta_vs_baseline"] is not None
