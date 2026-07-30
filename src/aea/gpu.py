from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return int(str(raw).strip())
    except ValueError:
        return default


def idle_mem_threshold_mb() -> int:
    """Max used memory (MB) for a GPU to count as idle when util is low."""
    return _env_int("AEA_GPU_IDLE_MEM_MB", 8000)


def idle_util_threshold_pct() -> int:
    """Max GPU utilization % for idle when enough free memory."""
    return _env_int("AEA_GPU_IDLE_UTIL", 30)


def idle_min_free_mb() -> int:
    """Minimum free memory (MB) required for idle-by-util path."""
    return _env_int("AEA_GPU_IDLE_MIN_FREE_MB", 4000)


@dataclass
class GpuInfo:
    index: int
    name: str
    mem_total_mb: int
    mem_used_mb: int
    util_pct: int
    processes: int

    @property
    def free_mb(self) -> int:
        return max(0, self.mem_total_mb - self.mem_used_mb)

    @property
    def is_idle(self) -> bool:
        """Heuristic: low util with headroom, or no procs and modest baseline mem."""
        mem_cap = idle_mem_threshold_mb()
        util_cap = idle_util_threshold_pct()
        min_free = idle_min_free_mb()
        if self.util_pct < util_cap and self.free_mb >= min_free:
            return True
        if self.processes == 0 and self.mem_used_mb < mem_cap and self.util_pct < util_cap:
            return True
        return False


def query_gpus() -> list[GpuInfo]:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=index,name,memory.total,memory.used,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=15,
        )
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        return []

    gpus: list[GpuInfo] = []
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 5:
            continue
        idx = int(parts[0])
        gpus.append(
            GpuInfo(
                index=idx,
                name=parts[1],
                mem_total_mb=int(float(parts[2])),
                mem_used_mb=int(float(parts[3])),
                util_pct=int(float(parts[4])),
                processes=_count_compute_procs(idx),
            )
        )
    return gpus


def _count_compute_procs(gpu_index: int) -> int:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                f"--id={gpu_index}",
                "--query-compute-apps=pid",
                "--format=csv,noheader",
            ],
            text=True,
            timeout=10,
        )
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        return 0
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    return len(lines)


def resolve_gpu_allowlist(allowed: list[int] | None = None) -> list[int]:
    """Return explicit allowlist, or all detected GPU indices when empty/None.

    Empty allowlist means \"any idle GPU\" — experiments are not pinned to a card.
    """
    if allowed:
        return list(allowed)
    return [g.index for g in query_gpus()]


def pick_idle_gpu(allowed: list[int] | None = None, reserved: set[int] | None = None) -> int | None:
    reserved = reserved or set()
    pool = resolve_gpu_allowlist(allowed)
    infos = {g.index: g for g in query_gpus()}
    for idx in pool:
        if idx in reserved:
            continue
        info = infos.get(idx)
        if info and info.is_idle:
            return idx
    return None


def parse_cuda_visible(env_text: str) -> int | None:
    m = re.search(r"CUDA_VISIBLE_DEVICES\s*=\s*([0-9]+)", env_text)
    if not m:
        return None
    return int(m.group(1))
