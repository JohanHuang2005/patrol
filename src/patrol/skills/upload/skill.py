"""Upload-skill — periodic upload with CRUP resumable protocol + legacy scp/copy."""

from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

from patrol.session import SessionStore, SkillRef
from patrol.skills.base import CAP_UPLOAD, SkillInfo, ToolSpec, TriggerEvent
from patrol.skills.upload.protocol import (
    DEFAULT_CHUNK_SIZE,
    DEFAULT_WINDOW,
    PHASE_DONE,
    ensure_crup_defaults,
    run_crup_tick,
)
from patrol.skills.upload.transport import LocalTransport, SshTransport, parse_ssh_dest


class UploadSkill:
    def describe(self) -> SkillInfo:
        return SkillInfo(
            name="upload",
            title="Periodic upload",
            description=(
                "Periodically upload a local file with CRUP resumable chunks "
                "(or legacy mock/copy/scp), verify, and adjust patrol interval."
            ),
            keywords=[
                "上传",
                "upload",
                "scp",
                "rsync",
                "sftp",
                "同步",
                "文件",
                "server",
                "远端",
                "copy",
                "续传",
                "断点",
                "resumable",
                "大文件",
            ],
            capabilities=[CAP_UPLOAD],
        )

    def draft_config(self, nl: str, ctx: dict[str, Any]) -> dict[str, Any]:
        src = _guess_src(nl)
        dest = _guess_dest(nl) or "records/_upload_mock_dest/"
        mode = _guess_mode(nl, dest)
        ssh_port = _guess_ssh_port(nl)
        chunk_size = _guess_int(nl, r"chunk_size\s*=\s*(\d+)", DEFAULT_CHUNK_SIZE)
        window = _guess_int(nl, r"window\s*=\s*(\d+)", DEFAULT_WINDOW)
        ssh_opts = _guess_ssh_opts(nl)
        cfg: dict[str, Any] = {
            "src": src,
            "dest": dest,
            "mode": mode,  # resumable | mock | copy | scp
            "verify": True,
            "retry": 2,
            "last_upload_at": None,
            "last_status": None,
            "chunk_size": chunk_size,
            "window": window,
            "ssh_port": ssh_port,
            "ssh_opts": ssh_opts,
        }
        return ensure_crup_defaults(cfg)

    def validate_config(self, config: dict[str, Any]) -> list[str]:
        errs: list[str] = []
        if not config.get("src"):
            errs.append("src is required")
        if not config.get("dest"):
            errs.append("dest is required")
        mode = str(config.get("mode") or "")
        if mode not in {"resumable", "mock", "copy", "scp"}:
            errs.append(f"unknown mode: {mode}")
        if mode == "resumable" and _looks_remote(str(config.get("dest") or "")):
            if not config.get("ssh_port") and "127.0.0.1" in str(config.get("dest")):
                # tunnel common; port strongly recommended but not hard-required
                pass
        return errs

    def briefing(self, store: SessionStore, ref: SkillRef) -> str:
        cfg = ref.config
        lines = [
            "### Upload-skill",
            f"- src: `{cfg.get('src')}`",
            f"- dest: `{cfg.get('dest')}`",
            f"- mode: `{cfg.get('mode')}`",
            f"- phase: `{cfg.get('phase')}`",
            f"- acked_bytes: `{cfg.get('acked_bytes')}` / file_size: `{cfg.get('file_size')}`",
            f"- chunk_size: `{cfg.get('chunk_size')}` window: `{cfg.get('window')}`",
            f"- ssh_port: `{cfg.get('ssh_port')}`",
            f"- last_status: `{cfg.get('last_status')}`",
            "- On wake: CRUP handshake/transfer/verify (or legacy scp/copy); failures shorten schedule.",
        ]
        return "\n".join(lines)

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec("upload_once", "Legacy one-shot mock/copy/scp upload."),
            ToolSpec("crup_tick", "Advance CRUP resumable upload by one tick."),
            ToolSpec("verify_remote", "Verify destination checksum / existence."),
            ToolSpec("log_action", "Append an action_log row."),
        ]

    def on_tick(self, store: SessionStore, ref: SkillRef) -> list[dict[str, Any]]:
        cfg = ensure_crup_defaults(dict(ref.config))
        src_raw = str(cfg.get("src") or "").strip()
        dest = str(cfg.get("dest") or "")
        mode = str(cfg.get("mode") or "mock")
        actions: list[dict[str, Any]] = []

        if not src_raw or src_raw in {".", "./"}:
            err = "src missing: (empty)"
            actions.append({"type": "upload_failed", "error": err})
            cfg["last_status"] = "src_missing"
            _persist_config(store, ref.name, cfg)
            store.append_jsonl(
                store.action_log_path,
                {"ts": time.time(), "skill": "upload", "action": "upload_failed", "error": err},
            )
            return actions
        src = Path(src_raw)
        if not src.exists() or not src.is_file():
            actions.append({"type": "upload_failed", "error": f"src missing: {src}"})
            cfg["last_status"] = "src_missing"
            _persist_config(store, ref.name, cfg)
            store.append_jsonl(
                store.action_log_path,
                {
                    "ts": time.time(),
                    "skill": "upload",
                    "action": "upload_failed",
                    "error": f"src missing: {src}",
                },
            )
            return actions

        if mode == "resumable":
            return self._on_tick_crup(store, ref, cfg, src, dest)
        return self._on_tick_legacy(store, ref, cfg, src, dest, mode)

    def _on_tick_crup(
        self,
        store: SessionStore,
        ref: SkillRef,
        cfg: dict[str, Any],
        src: Path,
        dest: str,
    ) -> list[dict[str, Any]]:
        dest_final = _resolve_dest_str(store, dest, src)
        if _looks_remote(dest):
            user, host, path = parse_ssh_dest(dest)
            if dest.endswith("/") or Path(path).suffix == "":
                path = str(Path(path) / src.name)
            port = cfg.get("ssh_port")
            transport = SshTransport(
                user,
                host,
                port=int(port) if port else None,
                ssh_opts=[str(x) for x in (cfg.get("ssh_opts") or [])],
            )
            dest_final = path
        else:
            dest_path = _resolve_dest(store, dest, "mock", src)
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            dest_final = str(dest_path)
            transport = LocalTransport(root=None)

        cfg, actions = run_crup_tick(cfg, src, transport, dest_final)
        _persist_config(store, ref.name, cfg)
        for row in actions:
            if "skill" not in row:
                row = {**row, "skill": "upload"}
            store.append_jsonl(store.action_log_path, row)
        return actions

    def _on_tick_legacy(
        self,
        store: SessionStore,
        ref: SkillRef,
        cfg: dict[str, Any],
        src: Path,
        dest: str,
        mode: str,
    ) -> list[dict[str, Any]]:
        actions: list[dict[str, Any]] = []
        try:
            dest_path = _resolve_dest(store, dest, mode, src)
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            if mode in ("mock", "copy"):
                shutil.copy2(src, dest_path)
            elif mode == "scp":
                import subprocess

                scp_cmd = ["scp", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new"]
                port = cfg.get("ssh_port")
                if port:
                    scp_cmd += ["-P", str(int(port))]
                for opt in cfg.get("ssh_opts") or []:
                    scp_cmd.append(str(opt))
                # If dest is directory-like, keep as given; scp accepts user@host:path
                scp_cmd += [str(src), dest]
                subprocess.run(scp_cmd, check=True, capture_output=True, text=True)
                dest_path = Path(dest)
            else:
                raise ValueError(f"unknown mode: {mode}")

            ok = True
            if cfg.get("verify", True) and mode in ("mock", "copy"):
                ok = dest_path.exists() and dest_path.stat().st_size > 0
            cfg["last_upload_at"] = time.time()
            cfg["last_status"] = "ok" if ok else "verify_failed"
            cfg["phase"] = PHASE_DONE if ok else cfg.get("phase")
            _persist_config(store, ref.name, cfg)
            row = {
                "ts": time.time(),
                "skill": "upload",
                "action": "upload_once",
                "src": str(src),
                "dest": str(dest_path),
                "mode": mode,
                "ok": ok,
            }
            store.append_jsonl(store.action_log_path, row)
            actions.append(row)
            if not ok:
                actions.append({"type": "verify_failed", "dest": str(dest_path)})
        except Exception as exc:  # noqa: BLE001
            cfg["last_status"] = "error"
            _persist_config(store, ref.name, cfg)
            row = {"ts": time.time(), "skill": "upload", "action": "upload_failed", "error": str(exc)}
            store.append_jsonl(store.action_log_path, row)
            actions.append(row)
        return actions

    def triggers(self, store: SessionStore, ref: SkillRef) -> list[TriggerEvent]:
        status = (ref.config or {}).get("last_status")
        if status in ("ok",):
            return [TriggerEvent("upload_ok", str(status))]
        if status in ("src_missing", "verify_failed", "error"):
            return [TriggerEvent("upload_failed", str(status), severity="warning")]
        return []

    def report_section(self, store: SessionStore, ref: SkillRef) -> str:
        cfg = ref.config or {}
        stats = cfg.get("stats") or {}
        lines = [
            "## Upload-skill",
            f"- src: {cfg.get('src')}",
            f"- dest: {cfg.get('dest')}",
            f"- mode: {cfg.get('mode')}",
            f"- phase: {cfg.get('phase')}",
            f"- last_status: {cfg.get('last_status')}",
            f"- last_upload_at: {cfg.get('last_upload_at')}",
            f"- acked_bytes: {cfg.get('acked_bytes')} / {cfg.get('file_size')}",
            f"- file_sha256: {cfg.get('file_sha256')}",
            f"- retransmit_bytes: {stats.get('retransmit_bytes')}",
            f"- chunks_ok/fail: {stats.get('chunks_ok')}/{stats.get('chunks_fail')}",
            f"- ticks: {stats.get('ticks')}",
        ]
        if store.action_log_path.exists():
            rows = [
                json.loads(l)
                for l in store.action_log_path.read_text(encoding="utf-8").splitlines()
                if l.strip()
            ]
            upload_rows = [r for r in rows if r.get("skill") == "upload"][-15:]
            lines += [
                "",
                "### Recent upload actions",
                "```json",
                json.dumps(upload_rows, ensure_ascii=False, indent=2),
                "```",
            ]
        return "\n".join(lines) + "\n"


def _guess_mode(nl: str, dest: str) -> str:
    low = nl.lower()
    # Explicit scp wins (avoid ssh_identity=...crup matching bare "crup").
    if re.search(r"(?:^|[^\w])scp(?:$|[^\w])", low) or "用 scp" in low or "用scp" in low:
        return "scp"
    resumable_hints = ("续传", "断点", "resumable", "大文件")
    if any(h in nl for h in resumable_hints) or "resumable" in low:
        return "resumable"
    if re.search(r"(?:^|[^\w])crup(?:$|[^\w])", low):
        return "resumable"
    if "mock" in low or "本地" in nl:
        return "mock"
    if _looks_remote(dest):
        # remote dest defaults to resumable (new primary capability)
        return "resumable"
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


def _guess_int(nl: str, pattern: str, default: int) -> int:
    m = re.search(pattern, nl, flags=re.I)
    if m:
        return int(m.group(1))
    return default


def _guess_src(nl: str) -> str | None:
    m = re.search(r"([A-Za-z]:[\\/][^\s,，\"']+?\.\w+)", nl)
    if m:
        return m.group(1)
    m = re.search(r"(/[\w\-./]+\.\w+)", nl)
    if m:
        return m.group(1)
    m = re.search(r"(examples/[\w\-./]+\.\w+)", nl)
    if m:
        return m.group(1)
    return None


def _guess_dest(nl: str) -> str | None:
    m = re.search(r"(?:到|to|→)\s*([^\s,，]+)", nl)
    if m:
        return m.group(1).strip("`'\"")
    m = re.search(r"([\w.-]+@[\w.-]+:\S+)", nl)
    if m:
        return m.group(1)
    return None


def _looks_remote(dest: str) -> bool:
    return "@" in dest and ":" in dest


def _resolve_dest(store: SessionStore, dest: str, mode: str, src: Path | None = None) -> Path:
    p = Path(dest)
    if mode in ("mock", "copy", "resumable"):
        if not p.is_absolute():
            p = store.root / p
        if str(dest).endswith("/") or p.suffix == "":
            name = src.name if src is not None else "uploaded.bin"
            return p / name
        return p
    return p


def _resolve_dest_str(store: SessionStore, dest: str, src: Path) -> str:
    if _looks_remote(dest):
        user, host, path = parse_ssh_dest(dest)
        if dest.endswith("/") or Path(path).suffix == "":
            path = str(Path(path) / src.name)
        return f"{user}@{host}:{path}"
    return str(_resolve_dest(store, dest, "resumable", src))


def _persist_config(store: SessionStore, skill_name: str, cfg: dict[str, Any]) -> None:
    plan = store.load_plan()
    if not plan:
        return
    for skill_ref in plan.skills:
        if skill_ref.name == skill_name:
            skill_ref.config = cfg
            break
    store.save_plan(plan, snapshot=False)
