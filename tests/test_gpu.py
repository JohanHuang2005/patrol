"""Tests for GPU idle heuristics, packing, and other-user exclusion (no nvidia-smi required)."""

from __future__ import annotations

from patrol.campaign import HardwareConfig
from patrol.gpu import (
    GpuInfo,
    idle_mem_threshold_mb,
    idle_util_threshold_pct,
    pick_idle_gpu,
    pick_launch_gpu,
    resolve_gpu_allowlist,
)


def test_idle_low_util_high_free():
    g = GpuInfo(index=0, name="test", mem_total_mb=81920, mem_used_mb=549, util_pct=10, processes=1)
    assert g.is_idle is True


def test_idle_no_procs_modest_mem():
    g = GpuInfo(index=1, name="test", mem_total_mb=81920, mem_used_mb=1200, util_pct=3, processes=0)
    assert g.is_idle is True


def test_busy_high_util():
    g = GpuInfo(index=2, name="test", mem_total_mb=81920, mem_used_mb=76446, util_pct=99, processes=2)
    assert g.is_idle is False


def test_busy_low_free_high_util():
    g = GpuInfo(index=3, name="test", mem_total_mb=81920, mem_used_mb=80000, util_pct=50, processes=1)
    assert g.is_idle is False


def test_blocked_by_other_user_never_idle():
    g = GpuInfo(
        index=0,
        name="t",
        mem_total_mb=81920,
        mem_used_mb=100,
        util_pct=0,
        processes=1,
        other_user_procs=1,
        other_user_names=["alice"],
        blocked_by_other_user=True,
    )
    assert g.is_idle is False


def test_env_thresholds(monkeypatch):
    monkeypatch.setenv("PATROL_GPU_IDLE_MEM_MB", "500")
    monkeypatch.setenv("PATROL_GPU_IDLE_UTIL", "5")
    monkeypatch.setenv("PATROL_GPU_IDLE_MIN_FREE_MB", "70000")
    assert idle_mem_threshold_mb() == 500
    assert idle_util_threshold_pct() == 5
    g = GpuInfo(index=0, name="t", mem_total_mb=81920, mem_used_mb=549, util_pct=50, processes=1)
    assert g.is_idle is False


def test_pick_idle_gpu_mock(monkeypatch):
    g0 = GpuInfo(index=0, name="a", mem_total_mb=81920, mem_used_mb=100, util_pct=0, processes=0)
    g1 = GpuInfo(index=1, name="b", mem_total_mb=81920, mem_used_mb=80000, util_pct=95, processes=2)
    monkeypatch.setattr("patrol.gpu.query_gpus", lambda *a, **k: [g0, g1])
    assert pick_idle_gpu([0, 1]) == 0
    assert pick_idle_gpu([1]) is None


def test_exclude_other_user_from_allowlist_and_pick(monkeypatch):
    """Other-user cards are removed; same-user idle cards remain shareable."""
    g0 = GpuInfo(
        index=0,
        name="other",
        mem_total_mb=81920,
        mem_used_mb=100,
        util_pct=0,
        processes=1,
        other_user_procs=1,
        other_user_names=["bob"],
        blocked_by_other_user=True,
    )
    g1 = GpuInfo(index=1, name="mine-idle", mem_total_mb=81920, mem_used_mb=200, util_pct=1, processes=0)
    g2 = GpuInfo(index=2, name="mine-busy", mem_total_mb=81920, mem_used_mb=70000, util_pct=90, processes=1)
    monkeypatch.setattr("patrol.gpu.query_gpus", lambda *a, **k: [g0, g1, g2])
    monkeypatch.setenv("PATROL_GPU_ALLOW_OTHER_USER", "0")

    assert resolve_gpu_allowlist([]) == [1, 2]
    assert resolve_gpu_allowlist([0, 1]) == [1]  # 0 dropped
    assert pick_idle_gpu([]) == 1
    # Cross-session style: reserved only within one session — GPU1 free for another pick if not reserved
    assert pick_idle_gpu([], reserved={1}) is None


def test_allow_other_user_env(monkeypatch):
    g0 = GpuInfo(
        index=0,
        name="other",
        mem_total_mb=81920,
        mem_used_mb=100,
        util_pct=0,
        processes=1,
        other_user_procs=1,
        blocked_by_other_user=False,  # as query_gpus would set when allow=1
    )
    monkeypatch.setattr("patrol.gpu.query_gpus", lambda *a, **k: [g0])
    assert pick_idle_gpu([]) == 0


def test_pick_launch_gpu_prefers_most_free(monkeypatch):
    g0 = GpuInfo(index=0, name="a", mem_total_mb=81920, mem_used_mb=10000, util_pct=5, processes=1)
    g1 = GpuInfo(index=1, name="b", mem_total_mb=81920, mem_used_mb=500, util_pct=5, processes=0)
    monkeypatch.setattr("patrol.gpu.query_gpus", lambda *a, **k: [g0, g1])
    hw = HardwareConfig(idle_min_free_mb=4000, max_jobs_per_gpu=2, launch_reserve_mb=2048)
    assert pick_launch_gpu([0, 1], hardware=hw) == 1


def test_pick_launch_gpu_respects_max_jobs_per_gpu(monkeypatch):
    g0 = GpuInfo(index=0, name="a", mem_total_mb=81920, mem_used_mb=500, util_pct=1, processes=1)
    monkeypatch.setattr("patrol.gpu.query_gpus", lambda *a, **k: [g0])
    hw = HardwareConfig(idle_min_free_mb=4000, max_jobs_per_gpu=1, launch_reserve_mb=2048)
    assert pick_launch_gpu([0], hardware=hw, planned_jobs={0: 0}) == 0
    assert pick_launch_gpu([0], hardware=hw, planned_jobs={0: 1}) is None


def test_pick_launch_gpu_packs_when_cap_raised(monkeypatch):
    g0 = GpuInfo(index=0, name="a", mem_total_mb=81920, mem_used_mb=500, util_pct=1, processes=1)
    monkeypatch.setattr("patrol.gpu.query_gpus", lambda *a, **k: [g0])
    hw = HardwareConfig(idle_min_free_mb=4000, max_jobs_per_gpu=2, launch_reserve_mb=2048)
    assert pick_launch_gpu([0], hardware=hw, planned_jobs={0: 1}, planned_mb={0: 2048}) == 0


def test_pick_launch_gpu_stops_when_planned_mb_exhausts_free(monkeypatch):
    g0 = GpuInfo(index=0, name="a", mem_total_mb=81920, mem_used_mb=500, util_pct=1, processes=0)
    monkeypatch.setattr("patrol.gpu.query_gpus", lambda *a, **k: [g0])
    hw = HardwareConfig(idle_min_free_mb=4000, max_jobs_per_gpu=None, launch_reserve_mb=2048)
    # free ≈ 81420; reserve almost all of it
    assert (
        pick_launch_gpu([0], hardware=hw, planned_jobs={0: 0}, planned_mb={0: 80000}) is None
    )


def test_pick_launch_gpu_skips_other_user(monkeypatch):
    g0 = GpuInfo(
        index=0,
        name="other",
        mem_total_mb=81920,
        mem_used_mb=100,
        util_pct=0,
        processes=1,
        blocked_by_other_user=True,
    )
    monkeypatch.setattr("patrol.gpu.query_gpus", lambda *a, **k: [g0])
    hw = HardwareConfig(idle_min_free_mb=4000, max_jobs_per_gpu=4)
    assert pick_launch_gpu([0], hardware=hw) is None


def test_dry_launch_nl_parsing():
    from patrol.skills.experiment.skill import _propose_dry_launch

    assert _propose_dry_launch("监督 toy，干跑")[0] is True
    assert _propose_dry_launch("dry_launch true")[0] is True
    assert _propose_dry_launch("dry run experiment")[0] is True
    assert _propose_dry_launch("正常训练")[0] is False
