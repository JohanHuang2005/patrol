"""Download-skill — pull a server file to a local/desktop endpoint (scp) or mock copy."""

from __future__ import annotations

import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from patrol.session import SessionStore, SkillRef
from patrol.skills.base import CAP_DOWNLOAD, SkillInfo, ToolSpec, TriggerEvent


class DownloadSkill:
    def describe(self) -> SkillInfo:
        return SkillInfo(
            name="download",
            title="Download to desktop",
            description=(
                "Pull a file from this server workspace to a reachable desktop "
                "endpoint via scp (or mock/copy for smoke tests)."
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
            ],
            capabilities=[CAP_DOWNLOAD],
        )

    def draft_config(self, nl: str, ctx: dict[str, Any]) -> dict[str, Any]:
        src = _guess_src(nl)
        dest = _guess_dest(nl) or "records/_download_mock_dest/"
        mode = _guess_mode(nl, dest)
        return {
            "src": src,
            "dest": dest,
            "mode": mode,  # scp | mock | copy
            "verify": True,
            "retry": 2,
            "ssh_port": _guess_ssh_port(nl),
            "ssh_opts": _guess_ssh_opts(nl),
            "last_download_at": None,
            "last_status": None,
            "proposal_notes": {
                "review_hint": (
                    "请确认：服务器源文件 src、桌面侧 dest（user@host:path 或本地 mock 路径）、"
                    "mode=scp|mock|copy。小文件也可直接用 Cursor 拖拽/Download，无需开 session。"
                ),
            },
        }

    def validate_config(self, config: dict[str, Any]) -> list[str]:
        errs: list[str] = []
        if not config.get("src"):
            errs.append("src is required (server-side file path)")
        if not config.get("dest"):
            errs.append("dest is required (desktop endpoint or local mock path)")
        mode = str(config.get("mode") or "")
        if mode not in {"scp", "mock", "copy"}:
            errs.append(f"unknown mode: {mode}; use scp|mock|copy")
        if mode == "scp" and not _looks_remote(str(config.get("dest") or "")):
            errs.append("mode=scp requires dest like user@host:/path/to/Desktop/file")
        return errs

    def briefing(self, store: SessionStore, ref: SkillRef) -> str:
        cfg = ref.config or {}
        return "\n".join(
            [
                "## download",
                f"- src: `{cfg.get('src')}`",
                f"- dest: `{cfg.get('dest')}`",
                f"- mode: `{cfg.get('mode')}`",
                f"- last_status: `{cfg.get('last_status')}`",
                "- On wake: whole-file scp (or mock/copy); success lengthens schedule, failure shortens it.",
            ]
        )

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec("download_once", "Transfer src to dest once (scp/mock/copy)."),
            ToolSpec("log_action", "Append an action_log row."),
        ]

    def on_tick(self, store: SessionStore, ref: SkillRef) -> list[dict[str, Any]]:
        cfg = dict(ref.config)
        src_raw = str(cfg.get("src") or "").strip()
        dest = str(cfg.get("dest") or "")
        mode = str(cfg.get("mode") or "mock")
        actions: list[dict[str, Any]] = []

        if not src_raw or src_raw in {".", "./"}:
            return self._fail(store, ref, cfg, "src missing: (empty)")

        src = Path(src_raw)
        if not src.is_absolute():
            cand = store.root / src
            src = cand if cand.exists() else src
        if not src.exists() or not src.is_file():
            return self._fail(store, ref, cfg, f"src missing: {src}")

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
            _persist_config(store, ref.name, cfg)
            row = {
                "ts": time.time(),
                "skill": "download",
                "action": "download_once",
                "src": str(src),
                "dest": dest_show,
                "mode": mode,
                "ok": ok,
            }
            store.append_jsonl(store.action_log_path, row)
            actions.append(row)
            if not ok:
                actions.append({"type": "verify_failed", "dest": dest_show})
        except Exception as exc:  # noqa: BLE001
            return self._fail(store, ref, cfg, str(exc))
        return actions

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
        if status == "ok":
            return [TriggerEvent("download_ok", str(status))]
        if status in ("src_missing", "verify_failed", "error"):
            return [TriggerEvent("download_failed", str(status), severity="warning")]
        return []

    def report_section(self, store: SessionStore, ref: SkillRef) -> str:
        cfg = ref.config or {}
        lines = [
            "## Download-skill",
            f"- src: {cfg.get('src')}",
            f"- dest: {cfg.get('dest')}",
            f"- mode: {cfg.get('mode')}",
            f"- last_status: {cfg.get('last_status')}",
            f"- last_download_at: {cfg.get('last_download_at')}",
        ]
        return "\n".join(lines) + "\n"


def _guess_mode(nl: str, dest: str) -> str:
    low = nl.lower()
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
    m = re.search(r"(/[\w\-./]+\.\w+)", nl)
    if m:
        return m.group(1)
    m = re.search(r"(examples/[\w\-./]+\.\w+)", nl)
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
