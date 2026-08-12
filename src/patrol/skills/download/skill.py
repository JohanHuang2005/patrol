"""Download-skill — scp/mock transfer, or watch Cursor-drag progress via /proc fd offset."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from patrol.session import SessionStore, SkillRef
from patrol.skills.base import CAP_DOWNLOAD, SkillInfo, ToolSpec, TriggerEvent

_MODES = frozenset({"scp", "mock", "copy", "watch"})


class DownloadSkill:
    def describe(self) -> SkillInfo:
        return SkillInfo(
            name="download",
            title="Download to desktop",
            description=(
                "Pull a server file to a desktop endpoint via scp/mock, or watch "
                "a file while the human downloads it via Cursor drag."
            ),
            keywords=[
                "下载",
                "download",
                "桌面",
                "desktop",
                "scp",
                "拉取",
                "传到本地",
                "本地",
                "文件",
                "rsync",
                "监控",
                "watch",
                "拖拽",
            ],
            capabilities=[CAP_DOWNLOAD],
        )

    def draft_config(self, nl: str, ctx: dict[str, Any]) -> dict[str, Any]:
        src = _guess_src(nl)
        mode = _guess_mode(nl, _guess_dest(nl) or "")
        dest = _guess_dest(nl)
        if mode == "watch":
            dest = dest or "manual:cursor-drag"
        else:
            dest = dest or "records/_download_mock_dest/"
        return {
            "src": src,
            "dest": dest,
            "mode": mode,  # scp | mock | copy | watch
            "verify": True,
            "retry": 2,
            "ssh_port": _guess_ssh_port(nl),
            "ssh_opts": _guess_ssh_opts(nl),
            "last_download_at": None,
            "last_status": None,
            "src_size_bytes": None,
            "src_mtime": None,
            "watch_ticks": 0,
            "transfer_pos": None,
            "transfer_pct": None,
            "transfer_bps": None,
            "transfer_eta_sec": None,
            "transfer_pid": None,
            "transfer_cmd": None,
            "stall_sec": 90,
            "proposal_notes": {
                "review_hint": (
                    "请确认：服务器源文件 src；mode=scp|mock|copy|watch。"
                    "watch=监控 Cursor/进程读取 src 的 fd 偏移作为传输进度（体积本身不会变）；"
                    "不代替传输。小文件也可直接拖拽无需 session。"
                ),
            },
        }

    def validate_config(self, config: dict[str, Any]) -> list[str]:
        errs: list[str] = []
        if not config.get("src"):
            errs.append("src is required (server-side file path)")
        mode = str(config.get("mode") or "")
        if mode not in _MODES:
            errs.append(f"unknown mode: {mode}; use scp|mock|copy|watch")
        if mode == "watch":
            return errs
        if not config.get("dest"):
            errs.append("dest is required (desktop endpoint or local mock path)")
        if mode == "scp" and not _looks_remote(str(config.get("dest") or "")):
            errs.append("mode=scp requires dest like user@host:/path/to/Desktop/file")
        return errs

    def briefing(self, store: SessionStore, ref: SkillRef) -> str:
        cfg = ref.config or {}
        mode = cfg.get("mode")
        lines = [
            "## download",
            f"- src: `{cfg.get('src')}`",
            f"- dest: `{cfg.get('dest')}`",
            f"- mode: `{mode}`",
            f"- last_status: `{cfg.get('last_status')}`",
        ]
        if mode == "watch":
            lines.append(
                "- On wake: find readers of src; report fd offset / pct / rate "
                "(manual Cursor download — patrol does not transfer)."
            )
            if cfg.get("transfer_pct") is not None:
                lines.append(
                    f"- progress: {cfg.get('transfer_pct')}% "
                    f"({_human_bytes(int(cfg.get('transfer_pos') or 0))} / "
                    f"{_human_bytes(int(cfg.get('src_size_bytes') or 0))})"
                )
        else:
            lines.append(
                "- On wake: whole-file scp (or mock/copy); success lengthens schedule, failure shortens it."
            )
        return "\n".join(lines)

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec("download_once", "Transfer src to dest once (scp/mock/copy)."),
            ToolSpec(
                "watch_src",
                "Watch transfer progress via reader fd offset on src (watch mode).",
            ),
            ToolSpec("log_action", "Append an action_log row."),
        ]

    def on_tick(self, store: SessionStore, ref: SkillRef) -> list[dict[str, Any]]:
        cfg = dict(ref.config)
        src_raw = str(cfg.get("src") or "").strip()
        dest = str(cfg.get("dest") or "")
        mode = str(cfg.get("mode") or "mock")

        if not src_raw or src_raw in {".", "./"}:
            return self._fail(store, ref, cfg, "src missing: (empty)")

        src = Path(src_raw)
        if not src.is_absolute():
            cand = store.root / src
            src = cand if cand.exists() else src
        if not src.exists() or not src.is_file():
            return self._fail(store, ref, cfg, f"src missing: {src}")

        if mode == "watch":
            return self._on_tick_watch(store, ref, cfg, src)

        try:
            if mode in ("mock", "copy"):
                dest_path = _resolve_local_dest(store, dest, src)
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest_path)
                ok = True
                if cfg.get("verify", True):
                    ok = dest_path.exists() and dest_path.stat().st_size == src.stat().st_size
                dest_show = str(dest_path)
            elif mode == "scp":
                dest_show = _resolve_remote_dest(dest, src)
                cmd = ["scp", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new"]
                port = cfg.get("ssh_port")
                if port:
                    cmd += ["-P", str(int(port))]
                for opt in cfg.get("ssh_opts") or []:
                    cmd.append(str(opt))
                cmd += [str(src), dest_show]
                subprocess.run(cmd, check=True, capture_output=True, text=True)
                ok = True
            else:
                raise ValueError(f"unknown mode: {mode}")

            cfg["last_download_at"] = time.time()
            cfg["last_status"] = "ok" if ok else "verify_failed"
            cfg["src_size_bytes"] = src.stat().st_size
            _persist_config(store, ref.name, cfg)
            row = {
                "ts": time.time(),
                "skill": "download",
                "action": "download_once",
                "src": str(src),
                "dest": dest_show,
                "mode": mode,
                "ok": ok,
                "src_size_bytes": cfg["src_size_bytes"],
            }
            store.append_jsonl(store.action_log_path, row)
            actions = [row]
            if not ok:
                actions.append({"type": "verify_failed", "dest": dest_show})
            return actions
        except Exception as exc:  # noqa: BLE001
            return self._fail(store, ref, cfg, str(exc))

    def _on_tick_watch(
        self,
        store: SessionStore,
        ref: SkillRef,
        cfg: dict[str, Any],
        src: Path,
    ) -> list[dict[str, Any]]:
        now = time.time()
        st = src.stat()
        size = int(st.st_size)
        mtime = float(st.st_mtime)
        ticks = int(cfg.get("watch_ticks") or 0) + 1
        prev_pos = cfg.get("transfer_pos")
        prev_ts = cfg.get("last_download_at")

        probe = _probe_transfer(src, size)
        pos = probe.get("pos")
        pid = probe.get("pid")
        cmd = probe.get("cmd")
        readers = int(probe.get("readers") or 0)

        bps: float | None = None
        eta: float | None = None
        pct: float | None = None
        if pos is not None and size > 0:
            pct = round(100.0 * float(pos) / float(size), 2)
            if prev_pos is not None and prev_ts:
                dt = max(1e-3, now - float(prev_ts))
                delta = int(pos) - int(prev_pos)
                if delta >= 0:
                    bps = float(delta) / dt
                    remain = max(0, size - int(pos))
                    eta = (remain / bps) if bps > 1e-6 else None

        stall_sec = float(cfg.get("stall_sec") or 90)
        if readers <= 0:
            if prev_pos is not None and size > 0 and int(prev_pos) >= max(0, size - 1):
                status = "done"
            elif prev_pos is not None and int(prev_pos) > 0:
                # Had a reader before; now gone mid-way — may be paused/cancelled.
                status = "idle"
            else:
                status = "idle"
        elif pos is not None and size > 0 and int(pos) >= max(0, size - 1):
            status = "done"
        elif (
            prev_pos is not None
            and pos is not None
            and int(pos) <= int(prev_pos)
            and prev_ts
            and (now - float(prev_ts)) >= stall_sec
        ):
            status = "stalled"
        elif prev_pos is not None and pos is not None and int(pos) > int(prev_pos):
            status = "transferring"
        elif readers > 0:
            status = "transferring" if (pos or 0) > 0 else "transferring"
        else:
            status = "idle"

        cfg["watch_ticks"] = ticks
        cfg["src_size_bytes"] = size
        cfg["src_mtime"] = mtime
        cfg["last_download_at"] = now
        cfg["last_status"] = status
        cfg["transfer_pos"] = pos
        cfg["transfer_pct"] = pct
        cfg["transfer_bps"] = bps
        cfg["transfer_eta_sec"] = eta
        cfg["transfer_pid"] = pid
        cfg["transfer_cmd"] = cmd
        cfg["transfer_readers"] = readers
        _persist_config(store, ref.name, cfg)

        row = {
            "ts": now,
            "skill": "download",
            "action": "watch_src",
            "src": str(src),
            "dest": cfg.get("dest") or "manual:cursor-drag",
            "mode": "watch",
            "ok": status not in ("stalled", "src_missing", "error"),
            "src_size_bytes": size,
            "src_size_human": _human_bytes(size),
            "src_mtime": mtime,
            "watch_ticks": ticks,
            "transfer_pos": pos,
            "transfer_pos_human": _human_bytes(int(pos)) if pos is not None else None,
            "transfer_pct": pct,
            "transfer_bps": bps,
            "transfer_bps_human": _human_rate(bps) if bps is not None else None,
            "transfer_eta_sec": eta,
            "transfer_pid": pid,
            "transfer_cmd": cmd,
            "transfer_readers": readers,
            "last_status": status,
            "note": "progress = reader fd offset on server src (Cursor drag)",
        }
        store.append_jsonl(store.action_log_path, row)
        return [row]

    def _fail(
        self,
        store: SessionStore,
        ref: SkillRef,
        cfg: dict[str, Any],
        err: str,
    ) -> list[dict[str, Any]]:
        status = "src_missing" if "src missing" in err else "error"
        cfg["last_status"] = status
        _persist_config(store, ref.name, cfg)
        row = {
            "ts": time.time(),
            "skill": "download",
            "action": "download_failed",
            "error": err,
        }
        store.append_jsonl(store.action_log_path, row)
        return [row, {"type": "download_failed", "error": err}]

    def triggers(self, store: SessionStore, ref: SkillRef) -> list[TriggerEvent]:
        status = (ref.config or {}).get("last_status")
        mode = (ref.config or {}).get("mode")
        if mode == "watch":
            if status == "stalled":
                return [TriggerEvent("download_failed", str(status), severity="warning")]
            if status == "done":
                return [TriggerEvent("download_ok", str(status))]
            if status in ("src_missing", "verify_failed", "error"):
                return [TriggerEvent("download_failed", str(status), severity="warning")]
            # transferring / idle: keep interval steady
            return []
        if status == "ok":
            return [TriggerEvent("download_ok", str(status))]
        if status in ("src_missing", "verify_failed", "error"):
            return [TriggerEvent("download_failed", str(status), severity="warning")]
        return []

    def enrich_notify(
        self, store: SessionStore, ref: SkillRef, payload: dict[str, Any]
    ) -> dict[str, Any]:
        # Download/file-transfer sessions keep the generic notify card (no experiment metrics).
        return {}

    def report_section(self, store: SessionStore, ref: SkillRef) -> str:
        cfg = ref.config or {}
        size = cfg.get("src_size_bytes")
        lines = [
            "## Download-skill",
            f"- src: {cfg.get('src')}",
            f"- dest: {cfg.get('dest')}",
            f"- mode: {cfg.get('mode')}",
            f"- last_status: {cfg.get('last_status')}",
            f"- last_download_at: {cfg.get('last_download_at')}",
        ]
        if size is not None:
            lines.append(f"- src_size: {_human_bytes(int(size))} ({size} bytes)")
        if cfg.get("mode") == "watch":
            pos = cfg.get("transfer_pos")
            pct = cfg.get("transfer_pct")
            bps = cfg.get("transfer_bps")
            eta = cfg.get("transfer_eta_sec")
            lines += [
                f"- watch_ticks: {cfg.get('watch_ticks')}",
                f"- transfer_progress: {pct}% "
                f"({_human_bytes(int(pos)) if pos is not None else '?'} / "
                f"{_human_bytes(int(size)) if size is not None else '?'})",
                f"- transfer_rate: {_human_rate(bps) if bps is not None else 'n/a'}",
                f"- transfer_eta_sec: {int(eta) if eta is not None else 'n/a'}",
                f"- transfer_pid: {cfg.get('transfer_pid')}",
                f"- transfer_readers: {cfg.get('transfer_readers')}",
                f"- transfer_cmd: {cfg.get('transfer_cmd')}",
                "- note: progress = reader fd offset (Cursor drag); src size does not change",
            ]
        return "\n".join(lines) + "\n"


def _human_bytes(n: int) -> str:
    x = float(n)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if x < 1024.0 or unit == "TiB":
            return f"{x:.2f} {unit}" if unit != "B" else f"{int(x)} B"
        x /= 1024.0
    return f"{n} B"


def _human_rate(bps: float | None) -> str:
    if bps is None:
        return "n/a"
    return f"{_human_bytes(int(bps))}/s"


def _probe_transfer(src: Path, size: int) -> dict[str, Any]:
    """Find processes reading ``src`` and report the farthest fd offset."""
    try:
        target = str(src.resolve())
    except OSError:
        target = str(src)
    best: dict[str, Any] | None = None
    readers = 0
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return {"pos": None, "pid": None, "cmd": None, "readers": 0}
    for pid_dir in proc_root.iterdir():
        if not pid_dir.name.isdigit():
            continue
        fd_dir = pid_dir / "fd"
        if not fd_dir.is_dir():
            continue
        try:
            for fd_path in fd_dir.iterdir():
                try:
                    link = os.readlink(fd_path)
                except OSError:
                    continue
                # readlink may be absolute path or '… (deleted)'
                if link != target and not (link.startswith(target) and link.endswith(" (deleted)")):
                    # also accept if resolved equal
                    try:
                        if str(Path(link).resolve()) != target:
                            continue
                    except OSError:
                        continue
                readers += 1
                pos = _fd_pos(pid_dir / "fdinfo" / fd_path.name)
                cmd = _pid_cmd(pid_dir)
                cand = {"pos": pos, "pid": int(pid_dir.name), "cmd": cmd, "fd": fd_path.name}
                if best is None or (pos is not None and (best.get("pos") is None or pos >= int(best["pos"]))):
                    best = cand
        except OSError:
            continue
    if not best:
        return {"pos": None, "pid": None, "cmd": None, "readers": readers}
    return {
        "pos": best.get("pos"),
        "pid": best.get("pid"),
        "cmd": best.get("cmd"),
        "readers": readers,
        "size": size,
    }


def _fd_pos(fdinfo: Path) -> int | None:
    try:
        text = fdinfo.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in text.splitlines():
        if line.startswith("pos:"):
            try:
                return int(line.split(":", 1)[1].strip())
            except ValueError:
                return None
    return None


def _pid_cmd(pid_dir: Path) -> str | None:
    try:
        raw = (pid_dir / "cmdline").read_bytes()
    except OSError:
        return None
    parts = [p.decode("utf-8", "replace") for p in raw.split(b"\0") if p]
    if not parts:
        try:
            return (pid_dir / "comm").read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return None
    # Keep it short for reports.
    joined = " ".join(parts)
    return joined if len(joined) <= 160 else joined[:157] + "..."


def _guess_mode(nl: str, dest: str) -> str:
    low = nl.lower()
    if any(h in nl for h in ("监控", "watch", "拖拽", "只看", "不要传")) or "mode=watch" in low:
        return "watch"
    if re.search(r"(?:^|[^\w])scp(?:$|[^\w])", low) or "用 scp" in low or "用scp" in low:
        return "scp"
    if "mock" in low or "冒烟" in nl:
        return "mock"
    if "copy" in low or "拷贝" in nl:
        return "copy"
    if _looks_remote(dest):
        return "scp"
    if any(h in nl for h in ("桌面", "desktop", "传到本地", "下载到")) and _looks_remote(dest):
        return "scp"
    return "mock"


def _guess_ssh_port(nl: str) -> int | None:
    m = re.search(r"ssh_port\s*=\s*(\d+)", nl, flags=re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"(?:-p|--port)\s*(\d+)", nl)
    if m:
        return int(m.group(1))
    return None


def _guess_ssh_opts(nl: str) -> list[str]:
    opts: list[str] = []
    m = re.search(r"ssh_identity\s*=\s*(\S+)", nl, flags=re.I)
    if m:
        opts += ["-i", m.group(1).strip("'\"")]
    m = re.search(r"(?:^|\s)-i\s+(\S+)", nl)
    if m and "-i" not in opts:
        opts += ["-i", m.group(1)]
    return opts


def _guess_src(nl: str) -> str | None:
    # Prefer explicit relative records/… before absolute — otherwise
    # "records/_foo/bar.bin" wrongly matches "/_foo/bar.bin".
    m = re.search(r"(records/[\w\-./]+\.\w+)", nl)
    if m:
        return m.group(1)
    m = re.search(r"(examples/[\w\-./]+\.\w+)", nl)
    if m:
        return m.group(1)
    m = re.search(r"(?<![\w])(/[\w\-./]+\.\w+)", nl)
    if m:
        return m.group(1)
    m = re.search(r"([A-Za-z]:[\\/][^\s,，\"']+?\.\w+)", nl)
    if m:
        return m.group(1)
    return None


def _guess_dest(nl: str) -> str | None:
    m = re.search(r"([\w.-]+@[\w.-]+:\S+)", nl)
    if m:
        return m.group(1)
    m = re.search(r"(?:到|to|→|下载到)\s*([^\s,，]+)", nl)
    if m:
        return m.group(1).strip("`'\"")
    return None


def _looks_remote(dest: str) -> bool:
    return "@" in dest and ":" in dest


def _resolve_local_dest(store: SessionStore, dest: str, src: Path) -> Path:
    p = Path(dest)
    if not p.is_absolute():
        p = store.root / p
    if str(dest).endswith("/") or p.suffix == "":
        return p / src.name
    return p


def _resolve_remote_dest(dest: str, src: Path) -> str:
    # user@host:path — if path looks like a directory, append src name
    user_host, _, path = dest.partition(":")
    if not path or dest.endswith("/") or Path(path).suffix == "":
        path = str(Path(path or ".") / src.name)
    return f"{user_host}:{path}"


def _persist_config(store: SessionStore, skill_name: str, cfg: dict[str, Any]) -> None:
    plan = store.load_plan()
    if not plan:
        return
    for skill_ref in plan.skills:
        if skill_ref.name == skill_name:
            skill_ref.config = cfg
            break
    store.save_plan(plan, snapshot=False)
