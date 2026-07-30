"""Tests for enqueue decisions and whitelist filtering."""

from __future__ import annotations

import time
from pathlib import Path

from aea.campaign import CampaignSpec, ExploreConfig, LaunchBlock, Objective
from aea.decisions import enqueue_from_pi
from aea.guardrails import filter_whitelist_overrides, validate_overrides
from aea.state import CampaignState, RunRecord


def _minimal_spec() -> CampaignSpec:
    return CampaignSpec(
        name="t",
        objective=Objective(primary_metric="score", higher_is_better=True),
        explore=ExploreConfig(whitelist=["lr", "width"]),
        seed_queue=[LaunchBlock(slug="b", variant="d", seed=0)],
    )


def test_filter_whitelist_rejects_unknown_key():
    assert filter_whitelist_overrides(["lr=0.01", "epochs=10"], ["lr"]) == ["lr=0.01"]


def test_filter_whitelist_rejects_injection():
    assert filter_whitelist_overrides(["lr=0.01; rm -rf /"], ["lr"]) == []


def test_validate_overrides_reasons():
    allowed, reasons = validate_overrides(["bad=1"], ["lr"])
    assert allowed == []
    assert any("not in explore whitelist" in r for r in reasons)


def test_enqueue_from_pi_success(tmp_path: Path):
    spec = _minimal_spec()
    state = CampaignState(name="t", started_at=time.time())
    block = LaunchBlock(slug="b", variant="d", seed=0, overrides=["lr=0.01"])
    parent_id = "parent1"
    state.runs[parent_id] = RunRecord(
        run_id=parent_id,
        status="done",
        label="p",
        launch=block.to_dict(),
        next_action="await_pi",
    )
    decisions = tmp_path / "decisions.jsonl"
    child = enqueue_from_pi(
        state=state,
        spec=spec,
        from_run_id=parent_id,
        overrides=["width=16"],
        hypothesis="wider",
        decisions_path=decisions,
    )
    assert child is not None
    assert child.status == "queued"
    assert state.llm_calls == 1


def test_enqueue_skip_duplicate(tmp_path: Path):
    spec = _minimal_spec()
    state = CampaignState(name="t", started_at=time.time())
    block = LaunchBlock(slug="b", variant="d", seed=0)
    parent_id = "parent1"
    state.runs[parent_id] = RunRecord(
        run_id=parent_id,
        status="done",
        label="p",
        launch=block.to_dict(),
    )
    decisions = tmp_path / "decisions.jsonl"
    first = enqueue_from_pi(
        state=state,
        spec=spec,
        from_run_id=parent_id,
        overrides=["lr=0.001"],
        hypothesis="",
        decisions_path=decisions,
    )
    assert first is not None
    second = enqueue_from_pi(
        state=state,
        spec=spec,
        from_run_id=parent_id,
        overrides=["lr=0.001"],
        hypothesis="",
        decisions_path=decisions,
    )
    assert second is None
