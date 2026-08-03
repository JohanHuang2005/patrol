from __future__ import annotations

import os
import pwd
import re
import subprocess
from dataclasses import dataclass, field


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
    return _env_int("AEA_GPU_IDLE_UTIL", 50)


def idle_min_free_mb() -> int:
    """Minimum free memory (MB) required for idle-by-util path."""
    return _env_int("AEA_GPU_IDLE_MIN_FREE_MB", 4000)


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


def allow_other_user() -> bool:
    """If true, do not exclude GPUs that have other users' compute apps."""
    raw = os.environ.get("AEA_GPU_ALLOW_OTHER_USER", "0")
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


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

    @property
    def is_idle(self) -> bool:
        """Heuristic: low util with headroom, or no procs and modest baseline mem.

        GPUs blocked by other users are never idle for AEA (unless allow_other_user).
        """
        if self.blocked_by_other_user:
            return False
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

    me = owner_username()
    allow_others = allow_other_user()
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


def gpus_excluded_other_user(infos: list[GpuInfo] | None = None) -> list[int]:
    infos = infos if infos is not None else query_gpus()
    return [g.index for g in infos if g.blocked_by_other_user]


def resolve_gpu_allowlist(allowed: list[int] | None = None) -> list[int]:
    """Return usable GPU indices after excluding other-user compute apps.

    Empty allowlist means \"any idle GPU owned/available to this user\" —
    experiments are not pinned to a card; multiple sessions share the pool.
    Explicit allowlist is a preferred/restricted subset, still filtered for
    other-user occupancy.
    """
    infos = query_gpus()
    usable = {g.index for g in infos if not g.blocked_by_other_user}
    if allowed:
        return [i for i in allowed if i in usable]
    return sorted(usable)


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
