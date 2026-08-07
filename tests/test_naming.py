"""Tests for bounded experiment naming."""

from __future__ import annotations

from patrol.campaign import LaunchBlock
from patrol.naming import explore_variant, queue_run_id, run_dir_basename


def test_explore_variant_bounded_and_stable():
    v1 = explore_variant(["lr=0.001", "batch_size=32"], salt="parent1")
    v2 = explore_variant(["batch_size=32", "lr=0.001"], salt="parent1")
    v3 = explore_variant(["lr=0.01"], salt="parent1")
    assert v1 == v2
    assert v1 != v3
    assert len(v1) == 9  # x + 8 hex
    assert not v1.startswith("default_e")


def test_explore_variant_does_not_chain():
    parent = "default_e12345_e67890_e11111"
    child = explore_variant(["lr=0.001"], salt="run_a")
    assert parent not in child


def test_run_dir_basename_short():
    block = LaunchBlock(
        slug="baseline",
        variant=explore_variant(["d_model=128"] * 20, salt="x"),
        seed=0,
    )
    name = run_dir_basename(block, timestamp="20260730-120000")
    assert len(name) <= 180
    assert "baseline__" in name


def test_queue_run_id_bounded():
    block = LaunchBlock(slug="baseline", variant="x" + "a" * 100, seed=0)
    rid = queue_run_id(block)
    assert len(rid) < 120
