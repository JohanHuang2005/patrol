"""Tests for enqueue decisions and whitelist filtering."""

from __future__ import annotations

import time
from pathlib import Path

from patrol.campaign import CampaignSpec, ExploreConfig, LaunchBlock, Objective
from patrol.decisions import (
    cancel_queued_from_pi,
    enqueue_from_pi,
    max_queue_depth_for_gpus,
    queue_allows_enqueue,
)
from patrol.queue import pending_queue_count
from patrol.guardrails import filter_whitelist_overrides, validate_overrides
from patrol.state import CampaignState, RunRecord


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
    assert (child.launch or {}).get("overrides") == ["width=16"]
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


def test_enqueue_keeps_pending_siblings(tmp_path: Path):
    spec = CampaignSpec(
        name="t",
        objective=Objective(primary_metric="score", higher_is_better=True),
        explore=ExploreConfig(whitelist=["lr", "width"], max_new_variants_per_tick=2),
        seed_queue=[LaunchBlock(slug="b", variant="d", seed=0)],
    )
    state = CampaignState(name="t", started_at=time.time())
    block = LaunchBlock(slug="b", variant="d", seed=0)
    parent_id = "parent1"
    state.runs[parent_id] = RunRecord(
        run_id=parent_id,
        status="done",
        label="p",
        launch=block.to_dict(),
        next_action="await_pi",
    )
    decisions = tmp_path / "decisions.jsonl"
    first = enqueue_from_pi(
        state=state,
        spec=spec,
        from_run_id=parent_id,
        overrides=["lr=0.001"],
        hypothesis="try low lr",
        decisions_path=decisions,
    )
    assert first is not None
    second = enqueue_from_pi(
        state=state,
        spec=spec,
        from_run_id=parent_id,
        overrides=["width=32"],
        hypothesis="wider",
        decisions_path=decisions,
    )
    assert second is not None
    assert first.status == "queued"
    assert second.status == "queued"
    assert pending_queue_count(state) == 2
    assert first.run_id in state.queue_order
    assert second.run_id in state.queue_order


def test_enqueue_does_not_merge_parent_overrides(tmp_path: Path):
    spec = _minimal_spec()
    state = CampaignState(name="t", started_at=time.time())
    parent_id = "parent1"
    state.runs[parent_id] = RunRecord(
        run_id=parent_id,
        status="done",
        label="p",
        launch=LaunchBlock(slug="b", variant="d", seed=0, overrides=["lr=0.01"]).to_dict(),
        next_action="await_pi",
    )
    child = enqueue_from_pi(
        state=state,
        spec=spec,
        from_run_id=parent_id,
        overrides=["width=16"],
        hypothesis="single factor vs seed",
        decisions_path=tmp_path / "decisions.jsonl",
    )
    assert child is not None
    assert (child.launch or {}).get("overrides") == ["width=16"]


def test_enqueue_respects_max_new_variants_per_tick(tmp_path: Path):
    spec = CampaignSpec(
        name="t",
        objective=Objective(primary_metric="score", higher_is_better=True),
        explore=ExploreConfig(whitelist=["lr", "width"], max_new_variants_per_tick=1),
        seed_queue=[LaunchBlock(slug="b", variant="d", seed=0)],
    )
    state = CampaignState(name="t", started_at=time.time())
    parent_id = "parent1"
    state.runs[parent_id] = RunRecord(
        run_id=parent_id,
        status="done",
        label="p",
        launch=LaunchBlock(slug="b", variant="d", seed=0).to_dict(),
        next_action="await_pi",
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
        overrides=["width=16"],
        hypothesis="",
        decisions_path=decisions,
    )
    assert second is None
    assert pending_queue_count(state) == 1
    journal = (tmp_path / "journal.jsonl").read_text(encoding="utf-8")
    assert "max_new_variants_per_tick" in journal


def test_enqueue_queue_backpressure(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("PATROL_MAX_QUEUE_DEPTH", "1")
    spec = _minimal_spec()
    state = CampaignState(name="t", started_at=time.time())
    block = LaunchBlock(slug="b", variant="d", seed=0)
    parent_a = "parent_a"
    parent_b = "parent_b"
    for pid in (parent_a, parent_b):
        state.runs[pid] = RunRecord(
            run_id=pid,
            status="done",
            label=pid,
            launch=block.to_dict(),
            next_action="await_pi",
        )
    decisions = tmp_path / "decisions.jsonl"
    first = enqueue_from_pi(
        state=state,
        spec=spec,
        from_run_id=parent_a,
        overrides=["lr=0.001"],
        hypothesis="",
        decisions_path=decisions,
    )
    assert first is not None
    second = enqueue_from_pi(
        state=state,
        spec=spec,
        from_run_id=parent_b,
        overrides=["width=16"],
        hypothesis="",
        decisions_path=decisions,
    )
    assert second is None
    assert queue_allows_enqueue(state, spec) == (False, "queue_backpressure:1/1")


def test_max_queue_depth_scales_with_gpus(monkeypatch):
    monkeypatch.delenv("PATROL_MAX_QUEUE_DEPTH", raising=False)
    # Explicit allowlist must not depend on live nvidia-smi (CI has none).
    monkeypatch.setattr("patrol.decisions.resolve_gpu_allowlist", lambda *a, **k: [])
    assert max_queue_depth_for_gpus([0, 1]) == 4
    assert max_queue_depth_for_gpus([]) >= 2


def test_cancel_queued_from_pi(tmp_path: Path):
    spec = _minimal_spec()
    state = CampaignState(name="t", started_at=time.time())
    parent_id = "parent1"
    state.runs[parent_id] = RunRecord(
        run_id=parent_id,
        status="done",
        label="p",
        launch=LaunchBlock(slug="b", variant="d", seed=0).to_dict(),
        next_action="await_pi",
    )
    decisions = tmp_path / "decisions.jsonl"
    child = enqueue_from_pi(
        state=state,
        spec=spec,
        from_run_id=parent_id,
        overrides=["lr=0.001"],
        hypothesis="",
        decisions_path=decisions,
    )
    assert child is not None
    cancelled = cancel_queued_from_pi(
        state=state,
        run_id=child.run_id,
        reason="conflicts with original brief",
        decisions_path=decisions,
    )
    assert cancelled is not None
    assert cancelled.status == "skipped"
    assert cancelled.next_action == "cancelled"
    assert cancelled.terminal_reason == "conflicts with original brief"
    assert pending_queue_count(state) == 0

    running = RunRecord(run_id="run_live", status="running", label="live")
    state.runs["run_live"] = running
    assert (
        cancel_queued_from_pi(
            state=state,
            run_id="run_live",
            reason="nope",
            decisions_path=decisions,
        )
        is None
    )
    assert running.status == "running"
