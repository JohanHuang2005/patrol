"""Upload-skill — periodic file upload with verify + action log."""

from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

from aea.session import SessionStore, SkillRef
from aea.skills.base import CAP_UPLOAD, SkillInfo, ToolSpec, TriggerEvent


class UploadSkill:
    def describe(self) -> SkillInfo:
        return SkillInfo(
            name="upload",
            title="Periodic upload",
            description="Periodically upload a local file to a remote/mock destination and verify.",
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
            ],
            capabilities=[CAP_UPLOAD],
        )

    def draft_config(self, nl: str, ctx: dict[str, Any]) -> dict[str, Any]:
        src = _guess_src(nl)
        dest = _guess_dest(nl) or "records/_upload_mock_dest/"
        mode = "mock" if ("mock" in nl.lower() or "本地" in nl or not _looks_remote(dest)) else "scp"
        return {
            "src": src,
            "dest": dest,
            "mode": mode,  # mock | copy | scp
            "verify": True,
            "retry": 2,
            "last_upload_at": None,
            "last_status": None,
        }

    def validate_config(self, config: dict[str, Any]) -> list[str]:
        errs: list[str] = []
        if not config.get("src"):
            errs.append("src is required")
        if not config.get("dest"):
            errs.append("dest is required")
        return errs

    def briefing(self, store: SessionStore, ref: SkillRef) -> str:
        cfg = ref.config
        return "\n".join(
            [
                "### Upload-skill",
                f"- src: `{cfg.get('src')}`",
                f"- dest: `{cfg.get('dest')}`",
                f"- mode: `{cfg.get('mode')}`",
                f"- last_status: `{cfg.get('last_status')}`",
                "- On wake: upload if src exists/changed, verify, log_action; on failure request shorter schedule.",
            ]
        )

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec("upload_once", "Upload src to dest once (mock/copy/scp)."),
            ToolSpec("verify_remote", "Verify destination file exists."),
            ToolSpec("log_action", "Append an action_log row."),
        ]

    def on_tick(self, store: SessionStore, ref: SkillRef) -> list[dict[str, Any]]:
        cfg = dict(ref.config)
        src_raw = str(cfg.get("src") or "").strip()
        dest = str(cfg.get("dest") or "")
        mode = str(cfg.get("mode") or "mock")
        actions: list[dict[str, Any]] = []
        # Empty src must not become Path(".") (exists=True) on some platforms.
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
                {"ts": time.time(), "skill": "upload", "action": "upload_failed", "error": f"src missing: {src}"},
            )
            return actions

        try:
            dest_path = _resolve_dest(store, dest, mode, src)
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            if mode in ("mock", "copy"):
                shutil.copy2(src, dest_path)
            elif mode == "scp":
                import subprocess

                subprocess.run(["scp", str(src), dest], check=True, capture_output=True, text=True)
                dest_path = Path(dest)  # may be remote; verify may skip
            else:
                raise ValueError(f"unknown mode: {mode}")

            ok = True
            if cfg.get("verify", True) and mode in ("mock", "copy"):
                ok = dest_path.exists() and dest_path.stat().st_size > 0
            cfg["last_upload_at"] = time.time()
            cfg["last_status"] = "ok" if ok else "verify_failed"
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
        cfg = ref.config
        lines = [
            "## Upload-skill",
            f"- src: {cfg.get('src')}",
            f"- dest: {cfg.get('dest')}",
            f"- mode: {cfg.get('mode')}",
            f"- last_status: {cfg.get('last_status')}",
            f"- last_upload_at: {cfg.get('last_upload_at')}",
        ]
        if store.action_log_path.exists():
            rows = [json.loads(l) for l in store.action_log_path.read_text(encoding="utf-8").splitlines() if l.strip()]
            upload_rows = [r for r in rows if r.get("skill") == "upload"][-10:]
            lines += ["", "### Recent upload actions", "```json", json.dumps(upload_rows, ensure_ascii=False, indent=2), "```"]
        return "\n".join(lines) + "\n"


def _guess_src(nl: str) -> str | None:
    # Windows absolute: C:\foo\bar.txt or C:/foo/bar.txt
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
    if mode in ("mock", "copy"):
        if not p.is_absolute():
            p = store.root / p
        if str(dest).endswith("/") or p.suffix == "":
            name = src.name if src is not None else "uploaded.bin"
            return p / name
        return p
    return p


def _persist_config(store: SessionStore, skill_name: str, cfg: dict[str, Any]) -> None:
    plan = store.load_plan()
    if not plan:
        return
    for ref in plan.skills:
        if ref.name == skill_name:
            ref.config = cfg
            break
    store.save_plan(plan, snapshot=False)
