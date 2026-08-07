"""GPU query / idle heuristics.

Threshold defaults are skill-owned (CampaignSpec.hardware). Env vars
(PATROL_GPU_*) remain optional ops overrides when a HardwareConfig field is
not supplied by the caller.
"""

from __future__ import annotations

import os

from patrol.env import env_get
import pwd
import re
import subprocess
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from patrol.campaign import HardwareConfig


def _env_int(name: str, default: int) -> int:
    raw = env_get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return int(str(raw).strip())
    except ValueError:
        return default


def idle_mem_threshold_mb(hardware: HardwareConfig | None = None) -> int:
    """Max used memory (MB) for a GPU to count as idle when util is low."""
    if env_get("PATROL_GPU_IDLE_MEM_MB"):
        return _env_int("PATROL_GPU_IDLE_MEM_MB", 8000)
    if hardware is not None:
        return int(hardware.idle_mem_mb)
    return 8000


def idle_util_threshold_pct(hardware: HardwareConfig | None = None) -> int:
    """Max GPU utilization % for idle when enough free memory."""
    if env_get("PATROL_GPU_IDLE_UTIL"):
        return _env_int("PATROL_GPU_IDLE_UTIL", 50)
    if hardware is not None:
        return int(hardware.idle_util_pct)
    return 50


def idle_min_free_mb(hardware: HardwareConfig | None = None) -> int:
    """Minimum free memory (MB) required for idle-by-util path."""
    if env_get("PATROL_GPU_IDLE_MIN_FREE_MB"):
        return _env_int("PATROL_GPU_IDLE_MIN_FREE_MB", 4000)
    if hardware is not None:
        return int(hardware.idle_min_free_mb)
    return 4000


def owner_username() -> str:
    """Linux user patrol treats as 'self' for GPU ownership boundary."""
    raw = env_get("PATROL_GPU_OWNER_USER")
    if raw is not None and str(raw).strip():
        return str(raw).strip()
    try:
        return os.getlogin()
    except OSError:
        pass
    for key in ("USER", "LOGNAME"):
        val = os.environ.get(key)
        if val and str(val).strip():
            return str(val).strip()
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except (KeyError, AttributeError, OSError):
        return ""


def allow_other_user(hardware: HardwareConfig | None = None) -> bool:
    """If true, do not exclude GPUs that have other users' compute apps."""
    raw = env_get("PATROL_GPU_ALLOW_OTHER_USER")
    if raw is not None and str(raw).strip():
        return str(raw).strip().lower() in ("1", "true", "yes", "on")
    if hardware is not None:
        return bool(hardware.allow_other_user)
    return False


@dataclass
class GpuInfo:
    index: int
    name: str
    mem_total_mb: int
    mem_used_mb: int
    util_pct: int
    processes: int
    other_user_procs: int = 0
    other_user_names: list[str] = field(default_factory=list)
    blocked_by_other_user: bool = False

    @property
    def free_mb(self) -> int:
        return max(0, self.mem_total_mb - self.mem_used_mb)

    def check_idle(self, hardware: HardwareConfig | None = None) -> bool:
        """Heuristic: low util with headroom, or no procs and modest baseline mem.

        GPUs blocked by other users are never idle for patrol (unless allow_other_user).
        """
        if self.blocked_by_other_user:
            return False
        mem_cap = idle_mem_threshold_mb(hardware)
        util_cap = idle_util_threshold_pct(hardware)
        min_free = idle_min_free_mb(hardware)
        if self.util_pct < util_cap and self.free_mb >= min_free:
            return True
        if self.processes == 0 and self.mem_used_mb < mem_cap and self.util_pct < util_cap:
            return True
        return False

    @property
    def is_idle(self) -> bool:
        """Idle under env/default thresholds (no skill hardware context)."""
        return self.check_idle(None)


def query_gpus(*, hardware: HardwareConfig | None = None) -> list[GpuInfo]:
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

    me = owner_username()
    allow_others = allow_other_user(hardware)
    gpus: list[GpuInfo] = []
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 5:
            continue
        idx = int(parts[0])
        apps = _compute_apps(idx)
        other_names = sorted(
            {
                u
                for _pid, u in apps
                if u and me and u != me
            }
        )
        other_n = sum(1 for _pid, u in apps if u and me and u != me)
        blocked = bool(other_n) and not allow_others
        gpus.append(
            GpuInfo(
                index=idx,
                name=parts[1],
                mem_total_mb=int(float(parts[2])),
                mem_used_mb=int(float(parts[3])),
                util_pct=int(float(parts[4])),
                processes=len(apps),
                other_user_procs=other_n,
                other_user_names=other_names,
                blocked_by_other_user=blocked,
            )
        )
    return gpus


def _compute_apps(gpu_index: int) -> list[tuple[int, str | None]]:
    """Return (pid, username) for compute apps on a GPU."""
    return [(pid, user) for pid, user, _mem in _compute_apps_detailed(gpu_index)]


def _compute_apps_detailed(gpu_index: int) -> list[tuple[int, str | None, int | None]]:
    """Return (pid, username, used_gpu_memory_mb) for compute apps on a GPU."""
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                f"--id={gpu_index}",
                "--query-compute-apps=pid,used_gpu_memory",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=10,
        )
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        # Fallback without memory column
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
            return []
        apps: list[tuple[int, str | None, int | None]] = []
        for ln in out.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            pid_s = ln.split(",")[0].strip()
            if not pid_s.isdigit():
                continue
            pid = int(pid_s)
            apps.append((pid, _pid_username(pid), None))
        return apps

    apps = []
    for ln in out.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        parts = [p.strip() for p in ln.split(",")]
        pid_s = parts[0] if parts else ""
        if not pid_s.isdigit():
            continue
        pid = int(pid_s)
        mem: int | None = None
        if len(parts) >= 2:
            mem_s = parts[1].replace("MiB", "").strip()
            try:
                mem = int(float(mem_s))
            except ValueError:
                mem = None
        apps.append((pid, _pid_username(pid), mem))
    return apps


def query_compute_app_memory() -> dict[int, int]:
    """Map pid → used_gpu_memory_mb across all GPUs (best-effort)."""
    out: dict[int, int] = {}
    for g in query_gpus():
        for pid, _user, mem in _compute_apps_detailed(g.index):
            if mem is not None:
                out[pid] = mem
    return out


def _pid_username(pid: int) -> str | None:
    """Resolve process owner via /proc/<pid>/status Uid → passwd."""
    status = f"/proc/{pid}/status"
    try:
        with open(status, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if line.startswith("Uid:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        uid = int(parts[1])
                        try:
                            return pwd.getpwuid(uid).pw_name
                        except KeyError:
                            return str(uid)
                    break
    except (OSError, PermissionError):
        pass
    # Fallback: ps
    try:
        out = subprocess.check_output(
            ["ps", "-o", "user=", "-p", str(pid)],
            text=True,
            timeout=5,
        )
        name = out.strip().split()[0] if out.strip() else ""
        return name or None
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired, IndexError):
        return None


def _count_compute_procs(gpu_index: int) -> int:
    return len(_compute_apps(gpu_index))


def gpus_excluded_other_user(
    infos: list[GpuInfo] | None = None,
    *,
    hardware: HardwareConfig | None = None,
) -> list[int]:
    infos = infos if infos is not None else query_gpus(hardware=hardware)
    return [g.index for g in infos if g.blocked_by_other_user]


def resolve_gpu_allowlist(
    allowed: list[int] | None = None,
    *,
    hardware: HardwareConfig | None = None,
) -> list[int]:
    """Return usable GPU indices after excluding other-user compute apps.

    Empty allowlist means \"any idle GPU owned/available to this user\" —
    experiments are not pinned to a card; multiple sessions share the pool.
    Explicit allowlist is a preferred/restricted subset, still filtered for
    other-user occupancy.
    """
    infos = query_gpus(hardware=hardware)
    usable = {g.index for g in infos if not g.blocked_by_other_user}
    if allowed:
        return [i for i in allowed if i in usable]
    return sorted(usable)


def launch_reserve_mb(hardware: HardwareConfig | None = None) -> int:
    """Per-launch memory reservation (MB) until nvidia-smi reflects the new process."""
    if env_get("PATROL_GPU_LAUNCH_RESERVE_MB"):
        return _env_int("PATROL_GPU_LAUNCH_RESERVE_MB", 2048)
    if hardware is not None:
        return max(0, int(hardware.launch_reserve_mb))
    return 2048


def max_jobs_per_gpu(hardware: HardwareConfig | None = None) -> int | None:
    """Max concurrent session jobs per GPU; None = memory-only packing."""
    if env_get("PATROL_GPU_MAX_JOBS_PER_GPU"):
        raw = str(env_get("PATROL_GPU_MAX_JOBS_PER_GPU") or "").strip().lower()
        if raw in ("", "null", "none", "0"):
            return None
        try:
            return max(1, int(raw))
        except ValueError:
            return 1
    if hardware is not None:
        cap = hardware.max_jobs_per_gpu
        if cap is None:
            return None
        try:
            return max(1, int(cap))
        except (TypeError, ValueError):
            return 1
    return 1


def pick_launch_gpu(
    allowed: list[int] | None = None,
    *,
    hardware: HardwareConfig | None = None,
    planned_mb: dict[int, int] | None = None,
    planned_jobs: dict[int, int] | None = None,
    infos: list[GpuInfo] | None = None,
) -> int | None:
    """Pick a GPU for the next launch by free-memory packing (not one-job-per-card).

    Candidates must:
    - not be blocked by other users
    - have effective_free = free_mb - planned_mb >= idle_min_free_mb
    - stay under max_jobs_per_gpu when that cap is set

    Among candidates, prefer the GPU with the largest effective_free.
    """
    planned_mb = planned_mb or {}
    planned_jobs = planned_jobs or {}
    pool = resolve_gpu_allowlist(allowed, hardware=hardware)
    gpu_infos = {g.index: g for g in (infos if infos is not None else query_gpus(hardware=hardware))}
    min_free = idle_min_free_mb(hardware)
    job_cap = max_jobs_per_gpu(hardware)

    best_idx: int | None = None
    best_free = -1
    for idx in pool:
        info = gpu_infos.get(idx)
        if info is None or info.blocked_by_other_user:
            continue
        jobs = int(planned_jobs.get(idx, 0))
        if job_cap is not None and jobs >= job_cap:
            continue
        effective_free = int(info.free_mb) - int(planned_mb.get(idx, 0))
        if effective_free < min_free:
            continue
        if effective_free > best_free:
            best_free = effective_free
            best_idx = idx
    return best_idx


def pick_idle_gpu(
    allowed: list[int] | None = None,
    reserved: set[int] | None = None,
    *,
    hardware: HardwareConfig | None = None,
) -> int | None:
    """Legacy util-based idle picker (skips ``reserved`` indices).

    Prefer ``pick_launch_gpu`` for session packing (free memory + max_jobs_per_gpu).
    """
    reserved = reserved or set()
    pool = resolve_gpu_allowlist(allowed, hardware=hardware)
    infos = {g.index: g for g in query_gpus(hardware=hardware)}
    for idx in pool:
        if idx in reserved:
            continue
        info = infos.get(idx)
        if info and info.check_idle(hardware):
            return idx
    return None


def parse_cuda_visible(env_text: str) -> int | None:
    m = re.search(r"CUDA_VISIBLE_DEVICES\s*=\s*([0-9]+)", env_text)
    if not m:
        return None
    return int(m.group(1))
