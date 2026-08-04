"""GPU query / idle heuristics.

Threshold defaults are skill-owned (CampaignSpec.hardware). Env vars
(AEA_GPU_*) remain optional ops overrides when a HardwareConfig field is
not supplied by the caller.
"""

from __future__ import annotations

import os
import pwd
import re
import subprocess
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aea.campaign import HardwareConfig


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return int(str(raw).strip())
    except ValueError:
        return default


def idle_mem_threshold_mb(hardware: HardwareConfig | None = None) -> int:
    """Max used memory (MB) for a GPU to count as idle when util is low."""
    if os.environ.get("AEA_GPU_IDLE_MEM_MB"):
        return _env_int("AEA_GPU_IDLE_MEM_MB", 8000)
    if hardware is not None:
        return int(hardware.idle_mem_mb)
    return 8000


def idle_util_threshold_pct(hardware: HardwareConfig | None = None) -> int:
    """Max GPU utilization % for idle when enough free memory."""
    if os.environ.get("AEA_GPU_IDLE_UTIL"):
        return _env_int("AEA_GPU_IDLE_UTIL", 50)
    if hardware is not None:
        return int(hardware.idle_util_pct)
    return 50


def idle_min_free_mb(hardware: HardwareConfig | None = None) -> int:
    """Minimum free memory (MB) required for idle-by-util path."""
    if os.environ.get("AEA_GPU_IDLE_MIN_FREE_MB"):
        return _env_int("AEA_GPU_IDLE_MIN_FREE_MB", 4000)
    if hardware is not None:
        return int(hardware.idle_min_free_mb)
    return 4000


def owner_username() -> str:
    """Linux user AEA treats as 'self' for GPU ownership boundary."""
    raw = os.environ.get("AEA_GPU_OWNER_USER")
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
    raw = os.environ.get("AEA_GPU_ALLOW_OTHER_USER")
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

        GPUs blocked by other users are never idle for AEA (unless allow_other_user).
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
    apps: list[tuple[int, str | None]] = []
    for ln in out.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        # csv may be "12345" or "12345, ..."
        pid_s = ln.split(",")[0].strip()
        if not pid_s.isdigit():
            continue
        pid = int(pid_s)
        apps.append((pid, _pid_username(pid)))
    return apps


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


def pick_idle_gpu(
    allowed: list[int] | None = None,
    reserved: set[int] | None = None,
    *,
    hardware: HardwareConfig | None = None,
) -> int | None:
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
