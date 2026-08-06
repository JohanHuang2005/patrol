"""Patrol sandbox boundary rules (Python mirror of Pi extension)."""

from pathlib import Path

from aea.patrol_sandbox import (
    assert_writable_path,
    is_forbidden_mentor_path,
    path_within_boundary,
)


def test_path_within_boundary_accepts_descendant(tmp_path: Path):
    child = tmp_path / "runs" / "a"
    child.mkdir(parents=True)
    assert path_within_boundary(child, tmp_path)
    assert path_within_boundary(tmp_path, tmp_path)


def test_path_within_boundary_rejects_escape(tmp_path: Path):
    outside = tmp_path.parent / "other"
    outside.mkdir(exist_ok=True)
    assert not path_within_boundary(outside, tmp_path)


def test_forbidden_mentor_paths():
    assert is_forbidden_mentor_path("/home/wangwenxuan")
    assert is_forbidden_mentor_path("/home/wangwenxuan/GTTworkspace/gtt-offline-rl")
    assert is_forbidden_mentor_path("/home/wangwenxuan/GTTworkspace/runtime/runs/x")
    assert not is_forbidden_mentor_path("/home/huangyouhan/projects/gtt-occ-aea")


def test_assert_writable_rejects_mentor_even_inside_fake_boundary():
    # Boundary cannot legitimately include mentor home; still hard-deny.
    reason = assert_writable_path(
        "/home/wangwenxuan/GTTworkspace/foo",
        "/home/wangwenxuan/GTTworkspace",
    )
    assert reason is not None
    assert "wangwenxuan" in reason


def test_assert_writable_ok_inside_project(tmp_path: Path):
    target = tmp_path / "runs" / "r1"
    target.mkdir(parents=True)
    assert assert_writable_path(target, tmp_path) is None
