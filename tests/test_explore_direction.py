"""Explore direction exhaustion + sanity bounds."""

from __future__ import annotations

import time
from pathlib import Path

from patrol.campaign import CampaignSpec, ExploreConfig, LaunchBlock, Objective
from patrol.decisions import enqueue_from_pi
from patrol.explore import DIRECTION_FAIL_LIMIT, check_sanity, record_explore_outcome
from patrol.skills.experiment.defaults import DEFAULT_SANITY
from patrol.state import CampaignState, MetricSnapshot, RunRecord


def _spec(higher: bool = True) -> CampaignSpec:
    return CampaignSpec(
        name="t",
        objective=Objective(primary_metric="score", higher_is_better=higher),
        explore=ExploreConfig(whitelist=["lr", "width", "batch_size"]),
        seed_queue=[LaunchBlock(slug="b", variant="d", seed=0)],
        sanity_bounds=dict(DEFAULT_SANITY),
    )


def _parent(state: CampaignState, *, best: float = 0.8) -> str:
    pid = "parent1"
    state.runs[pid] = RunRecord(
        run_id=pid,
        status="done",
        label="p",
        launch=LaunchBlock(slug="b", variant="d", seed=0, overrides=["lr=0.01"]).to_dict(),
        next_action="await_pi",
        metric=MetricSnapshot(
            step=1, primary=best, best=best, final=best, updated_at=time.time(), source="t"
        ),
    )
    return pid


def test_sanity_rejects_absurd_batch():
    bounds = DEFAULT_SANITY
    assert check_sanity(["batch_size=70000"], bounds=bounds) is not None
    assert check_sanity(["batch_size=64"], bounds=bounds) is None
    assert check_sanity(["lr=0.001"], bounds=bounds) is None
    # No skill bounds → skip (agent does not own defaults)
    assert check_sanity(["batch_size=70000"]) is None


def test_direction_exhausted_after_three_worse(tmp_path: Path):
    spec = _spec(higher=True)
    state = CampaignState(name="t", started_at=time.time())
    parent = _parent(state, best=0.8)
    decisions = tmp_path / "decisions.jsonl"

    # Simulate 3 consecutive worse children on direction "lr"
    for i, val in enumerate([0.7, 0.6, 0.5]):
        child = RunRecord(
            run_id=f"c{i}",
            status="done",
            label="c",
            explored_from=parent,
            explore_direction="lr",
            reference_metric=0.8,
            metric=MetricSnapshot(
                step=1, primary=val, best=val, final=val, updated_at=time.time(), source="t"
            ),
        )
        state.runs[child.run_id] = child
        out = record_explore_outcome(state, spec, child)
        assert out is not None
        assert out["worse"] is True

    assert int(state.explore_dirs["lr"]["consecutive_failures"]) >= DIRECTION_FAIL_LIMIT

    fourth = enqueue_from_pi(
        state=state,
        spec=spec,
        from_run_id=parent,
        overrides=["lr=0.0001"],
        hypothesis="still lr",
        decisions_path=decisions,
    )
    assert fourth is None
    journal = tmp_path / "journal.jsonl"
    text = journal.read_text(encoding="utf-8")
    assert "direction_exhausted" in text


def test_direction_reset_on_improvement(tmp_path: Path):
    spec = _spec(higher=True)
    state = CampaignState(name="t", started_at=time.time())
    parent = _parent(state, best=0.5)
    for i, val in enumerate([0.4, 0.3]):
        child = RunRecord(
            run_id=f"c{i}",
            status="done",
            label="c",
            explored_from=parent,
            explore_direction="lr",
            reference_metric=0.5,
            metric=MetricSnapshot(
                step=1, primary=val, best=val, final=val, updated_at=time.time(), source="t"
            ),
        )
        state.runs[child.run_id] = child
        record_explore_outcome(state, spec, child)
    # Improve
    good = RunRecord(
        run_id="good",
        status="done",
        label="c",
        explored_from=parent,
        explore_direction="lr",
        reference_metric=0.5,
        metric=MetricSnapshot(
            step=1, primary=0.9, best=0.9, final=0.9, updated_at=time.time(), source="t"
        ),
    )
    state.runs["good"] = good
    out = record_explore_outcome(state, spec, good)
    assert out is not None
    assert out["worse"] is False
    assert state.explore_dirs["lr"]["consecutive_failures"] == 0


def test_sanity_reject_via_enqueue(tmp_path: Path):
    spec = _spec()
    state = CampaignState(name="t", started_at=time.time())
    parent = _parent(state)
    decisions = tmp_path / "decisions.jsonl"
    child = enqueue_from_pi(
        state=state,
        spec=spec,
        from_run_id=parent,
        overrides=["batch_size=70000"],
        hypothesis="oops",
        decisions_path=decisions,
    )
    assert child is None
    assert "sanity_bounds" in (tmp_path / "journal.jsonl").read_text(encoding="utf-8")
