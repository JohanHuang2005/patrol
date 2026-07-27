"""GTT managed-registry adapter: prepare → run_dir → execute (tmux)."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import time
from pathlib import Path

from aea.adapters.base import ExperimentAdapter, LaunchResult
from aea.campaign import CampaignSpec, LaunchBlock


def parse_json_blobs(text: str) -> list[dict]:
    """Extract top-level JSON objects from mixed stdout (prepared + final)."""
    out: list[dict] = []
    decoder = json.JSONDecoder()
    i = 0
    while i < len(text):
        if text[i] != "{":
            i += 1
            continue
        try:
            obj, end = decoder.raw_decode(text, i)
        except json.JSONDecodeError:
            i += 1
            continue
        if isinstance(obj, dict):
            out.append(obj)
        i = end
    return out


def pick_run_dir(blobs: list[dict]) -> str | None:
    for blob in reversed(blobs):
        rd = blob.get("run_dir")
        if isinstance(rd, str) and rd.strip():
            return rd.strip()
    return None


def find_run_dir_by_tmux(workspace: Path, tmux_session: str) -> Path | None:
    """Heal orphan AEA state: locate managed run by recorded tmux session."""
    if not tmux_session:
        return None
    roots = [
        workspace / "runtime" / "runs" / "gtt-offline-rl",
        workspace / "runtime" / "runs" / "gtt-rl",
    ]
    hits: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("run_state.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            if data.get("tmux_session") == tmux_session:
                hits.append(path.parent)
    if not hits:
        return None
    hits.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return hits[0]


class GttAdapter(ExperimentAdapter):
    """Bridge to GTT managed registry (prepare/execute split)."""

    def __init__(self, spec: CampaignSpec) -> None:
        super().__init__(spec)
        self.workspace = Path(spec.gtt_workspace)
        skill = Path.home() / ".codex" / "skills" / "gtt-experiment-registry" / "scripts"
        self.invoke_launch = skill / "invoke_launch_registry.py"
        self.invoke_sync = skill / "invoke_sync_registry.py"

    def launch(self, block: LaunchBlock, *, gpu: int, dry_run: bool = False) -> LaunchResult:
        if not self.invoke_launch.exists():
            return LaunchResult(
                ok=False,
                tmux_session=None,
                run_dir=None,
                message=f"missing launcher: {self.invoke_launch}",
            )

        session = (
            f"aea_{self.spec.name}_{block.slug}_{block.variant}_s{block.seed}_{int(time.time()) % 100000}"
        )
        session = session.replace("/", "_")[:80]
        env_items = {
            "UV_CACHE_DIR": str(Path.home() / ".cache" / "uv"),
            "MUJOCO_GL": "egl",
            "CUDA_VISIBLE_DEVICES": str(gpu),
            "GTT_WORKSPACE": str(self.workspace),
            **(block.required_env or {}),
        }

        try:
            if dry_run:
                out = self._run_sync(self._cmd(block, session, env_items, mode="dry"), env_items)
                run_dir = pick_run_dir(parse_json_blobs(out.stdout + "\n" + out.stderr))
                ok = out.returncode == 0 and bool(run_dir)
                return LaunchResult(
                    ok=ok,
                    tmux_session=session,
                    run_dir=run_dir,
                    message=(out.stdout + out.stderr)[-1200:],
                    dry_run=True,
                )

            # Phase 1: prepare → immediate run_dir (before training).
            prep = self._run_sync(self._cmd(block, session, env_items, mode="prepare"), env_items)
            run_dir = pick_run_dir(parse_json_blobs(prep.stdout + "\n" + prep.stderr))
            if prep.returncode != 0 or not run_dir:
                return LaunchResult(
                    ok=False,
                    tmux_session=None,
                    run_dir=None,
                    message=f"prepare failed: {(prep.stdout + prep.stderr)[-1200:]}",
                )

            # Phase 2: execute prepared dir in tmux (non-blocking).
            exec_cmd = self._cmd(block, session, env_items, mode="execute", run_dir=run_dir)
            return self._start_detached(session, gpu, exec_cmd, run_dir=run_dir)
        except Exception as exc:  # noqa: BLE001
            return LaunchResult(ok=False, tmux_session=None, run_dir=None, message=str(exc), dry_run=dry_run)

    def resolve_missing_run_dir(self, *, tmux_session: str | None) -> str | None:
        if not tmux_session:
            return None
        found = find_run_dir_by_tmux(self.workspace, tmux_session)
        return str(found) if found else None

    def sync_registry(self) -> str:
        if not self.invoke_sync.exists():
            return f"missing sync script: {self.invoke_sync}"
        try:
            proc = subprocess.run(
                ["uv", "run", "python", str(self.invoke_sync), "scan"],
                cwd=str(self.workspace),
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
            return ((proc.stdout or "") + (proc.stderr or ""))[-2000:]
        except Exception as exc:  # noqa: BLE001
            return f"sync failed: {exc}"

    def _cmd(
        self,
        block: LaunchBlock,
        session: str,
        env_items: dict[str, str],
        *,
        mode: str,
        run_dir: str | None = None,
    ) -> list[str]:
        entrypoint = block.entrypoint or self._default_entrypoint(block)
        cmd: list[str] = [
            "uv",
            "run",
            "python",
            str(self.invoke_launch),
            "--repo",
            block.repo,
            "--task",
            block.task,
            "--dataset",
            block.dataset,
            "--family",
            block.family or "offline_rl",
            "--slug",
            block.slug,
            "--method",
            block.method,
            "--variant",
            block.variant,
            "--seed",
            str(block.seed),
            "--primary-metric",
            block.primary_metric or self.spec.objective.primary_metric,
            "--tmux-session",
            session,
        ]
        if block.config_name:
            cmd.extend(["--config-name", block.config_name])
        for tag in block.tags or []:
            cmd.extend(["--tag", tag])
        for k, v in env_items.items():
            cmd.extend(["--env", f"{k}={v}"])
        if mode == "dry":
            cmd.append("--dry-run")
        elif mode == "prepare":
            cmd.append("--prepare-only")
        elif mode == "execute":
            if not run_dir:
                raise ValueError("execute mode requires run_dir")
            cmd.extend(["--from-run-dir", run_dir])
        cmd.append("--")
        cmd.extend(entrypoint)
        for ov in block.overrides or []:
            cmd.append(ov)
        return cmd

    def _run_sync(self, cmd: list[str], env_items: dict[str, str]) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, **env_items}
        return subprocess.run(
            cmd,
            cwd=str(self.workspace),
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )

    def _start_detached(self, session: str, gpu: int, cmd: list[str], *, run_dir: str) -> LaunchResult:
        inner = (
            f"source {shlex.quote(str(self.workspace / 'env.sh'))}; "
            f"export CUDA_VISIBLE_DEVICES={gpu}; "
            f"cd {shlex.quote(str(self.workspace))}; "
            + " ".join(shlex.quote(x) for x in cmd)
        )
        try:
            subprocess.run(
                ["tmux", "new-session", "-d", "-s", session, inner],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            return LaunchResult(
                ok=True,
                tmux_session=session,
                run_dir=run_dir,
                message=f"tmux {session} -> {run_dir}",
            )
        except FileNotFoundError:
            log_dir = Path(self.spec.resolved_report_dir(None)) / "launch_logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / f"{session}.log"
            with log_path.open("w", encoding="utf-8") as fh:
                subprocess.Popen(
                    ["bash", "-lc", inner],
                    cwd=str(self.workspace),
                    stdout=fh,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            return LaunchResult(
                ok=True,
                tmux_session=None,
                run_dir=run_dir,
                message=f"Popen log={log_path} -> {run_dir}",
            )
        except subprocess.CalledProcessError as exc:
            return LaunchResult(
                ok=False,
                tmux_session=None,
                run_dir=run_dir,
                message=f"tmux failed: {exc.stderr or exc.stdout or exc}",
            )

    def _default_entrypoint(self, block: LaunchBlock) -> list[str]:
        config = block.config_name or "train_reacher_gtt_prob_coef005"
        return [
            "uv",
            "run",
            "python",
            "-m",
            "siemens.gtt_offline_rl.pipelines.train",
            f"--config-name={config}",
        ]
