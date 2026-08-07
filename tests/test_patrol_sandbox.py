"""Patrol sandbox boundary rules (Python mirror of Pi extension)."""

from pathlib import Path

from patrol.patrol_sandbox import (
    assert_writable_path,
    forbidden_write_prefixes,
    is_forbidden_write_path,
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


def test_forbidden_prefixes_empty_by_default(monkeypatch):
    monkeypatch.delenv("PATROL_FORBIDDEN_WRITE_PREFIXES", raising=False)
    monkeypatch.delenv("AEA_FORBIDDEN_WRITE_PREFIXES", raising=False)
    assert forbidden_write_prefixes() == []
    assert not is_forbidden_write_path("/tmp/anything")


def test_forbidden_prefixes_from_env(monkeypatch, tmp_path: Path):
    deny = tmp_path / "readonly_tree"
    deny.mkdir()
    monkeypatch.setenv("PATROL_FORBIDDEN_WRITE_PREFIXES", str(deny))
    assert is_forbidden_write_path(deny / "child")
    assert is_forbidden_write_path(deny)
    assert not is_forbidden_write_path(tmp_path / "ok")


def test_assert_writable_rejects_forbidden_even_inside_fake_boundary(monkeypatch, tmp_path: Path):
    deny = tmp_path / "readonly_tree"
    deny.mkdir()
    monkeypatch.setenv("PATROL_FORBIDDEN_WRITE_PREFIXES", str(deny))
    reason = assert_writable_path(deny / "foo", deny)
    assert reason is not None
    assert "FORBIDDEN" in reason


def test_assert_writable_ok_inside_project(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("PATROL_FORBIDDEN_WRITE_PREFIXES", raising=False)
    monkeypatch.delenv("AEA_FORBIDDEN_WRITE_PREFIXES", raising=False)
    target = tmp_path / "runs" / "r1"
    target.mkdir(parents=True)
    assert assert_writable_path(target, tmp_path) is None
