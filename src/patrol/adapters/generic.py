from __future__ import annotations

import json
import os

from patrol.env import env_get
import shlex
import subprocess
import time
from pathlib import Path

from patrol.adapters.base import ExperimentAdapter, LaunchResult
from patrol.naming import run_dir_basename
from patrol.campaign import CampaignSpec, LaunchBlock
from patrol.contract import load_project_contract, render_command, validate_campaign_against_project


class GenericAdapter(ExperimentAdapter):
    """Launch/monitor any project that satisfies docs/CONTRACT.md."""

    def __init__(self, spec: CampaignSpec) -> None:
        super().__init__(spec)
        if not spec.project_root:
            raise ValueError("adapter=generic requires campaign.project_root")
        self.project = load_project_contract(spec.project_root)
        bad = validate_campaign_against_project(
            whitelist=spec.explore.whitelist,
            project=self.project,
        )
        if bad:
            raise ValueError(
                f"campaign explore.whitelist not subset of project whitelist: {bad}; "
                f"project allows {self.project.whitelist}"
            )
        self.project.runs_root.mkdir(parents=True, exist_ok=True)

    def launch(self, block: LaunchBlock, *, gpu: int, dry_run: bool = False) -> LaunchResult:
        run_id = run_dir_basename(block)
        run_dir = self.project.runs_root / run_id
        run_dir.mkdir(parents=True, exist_ok=False)
        overrides_file = run_dir / "overrides.txt"
        overrides = list(block.overrides or [])
        overrides_file.write_text(
            "\n".join(overrides) + ("\n" if overrides else ""),
            encoding="utf-8",
        )
        manifest = {
            "patrol_version": 1,
            "run_id": run_id,
            "slug": block.slug,
            "variant": block.variant,
            "method": block.method,
            "seed": block.seed,
            "gpu": gpu,
            "overrides": overrides,
            "tags": block.tags,
            "created_at": time.time(),
            "campaign": self.spec.name,
        }
        (run_dir / "run_manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        mapping = {
            "run_dir": str(run_dir),
            "gpu": str(gpu),
            "seed": str(block.seed),
            "slug": block.slug,
            "variant": block.variant,
            "method": block.method,
            "overrides_file": str(overrides_file),
        }
        cmd = render_command(self.project.launch.command, mapping)
        workdir = Path(self.project.launch.workdir) if self.project.launch.workdir else self.project.root
        if not workdir.is_absolute():
            workdir = self.project.root / workdir

        if dry_run:
            (run_dir / "status.json").write_text(
                json.dumps(
                    {"status": "done", "pid": None, "dry_run": True, "exit_code": 0},
                    indent=2,
                ),
                encoding="utf-8",
            )
            (run_dir / "metrics.jsonl").write_text(
                json.dumps({"step": 0, self.project.primary_metric: 0.0}) + "\n",
                encoding="utf-8",
            )
            (run_dir / "train.log").write_text("DRY_RUN\nEXIT_CODE=0\n", encoding="utf-8")
            return LaunchResult(
                ok=True,
                tmux_session=None,
                run_dir=str(run_dir),
                message=f"dry-run created {run_dir}; cmd={' '.join(cmd)}",
                dry_run=True,
            )

        session = f"patrol_{self.spec.name}_{run_id}"[:80].replace("/", "_")
        # Ensure uniqueness: append hash if truncated
        import hashlib
        full_name = f"patrol_{self.spec.name}_{run_id}".replace("/", "_")
        if len(full_name) > 80:
            short_hash = hashlib.md5(run_id.encode()).hexdigest()[:6]
            session = f"patrol_{self.spec.name}_{short_hash}"[:80].replace("/", "_")
        log_path = run_dir / "train.log"
        env_exports = {
            "CUDA_VISIBLE_DEVICES": str(gpu),
            "PATROL_RUN_DIR": str(run_dir),
            "PATROL_OVERRIDES_FILE": str(overrides_file),
            **self.project.launch.env,
            **(block.required_env or {}),
        }
        # Forward optional host env needed by example scripts (no hardcoded paths in repo).
        for key in ("PATROL_GYMNASIUM_SITE", "PYTHONPATH", "UV_CACHE_DIR"):
            val = env_get(key) if key.startswith("PATROL_") else os.environ.get(key)
            if val and key not in env_exports:
                env_exports[key] = val
        wrap = run_dir / "_launch.sh"
        wrap.write_text(
            "#!/usr/bin/env bash\n"
            "set -uo pipefail\n"
            f"cd {shlex.quote(str(workdir))}\n"
            + "\n".join(f"export {k}={shlex.quote(v)}" for k, v in env_exports.items())
            + "\n"
            + f"LOG={shlex.quote(str(log_path))}\n"
            + f"STATUS={shlex.quote(str(run_dir / 'status.json'))}\n"
            + "echo '{\"status\":\"running\",\"pid\":'\"$$\"'}' > \"$STATUS\"\n"
            + "("
            + " ".join(shlex.quote(x) for x in cmd)
            + ") >>\"$LOG\" 2>&1\n"
            + "ec=$?\n"
            + "echo EXIT_CODE=$ec >>\"$LOG\"\n"
            + "if [[ $ec -eq 0 ]]; then st=done; else st=failed; fi\n"
            + "python3 - \"$STATUS\" \"$st\" \"$ec\" <<'PY'\n"
            + "import json,sys\n"
            + "path,status,ec=sys.argv[1],sys.argv[2],int(sys.argv[3])\n"
            + "open(path,'w',encoding='utf-8').write(json.dumps({'status':status,'exit_code':ec})+'\\n')\n"
            + "PY\n"
            + "exit $ec\n",
            encoding="utf-8",
        )
        wrap.chmod(0o755)

        try:
            subprocess.run(
                ["tmux", "new-session", "-d", "-s", session, str(wrap)],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            return LaunchResult(
                ok=True,
                tmux_session=session,
                run_dir=str(run_dir),
                message=f"tmux {session} -> {run_dir}",
            )
        except FileNotFoundError:
            with log_path.open("w", encoding="utf-8") as fh:
                proc = subprocess.Popen(
                    ["bash", str(wrap)],
                    stdout=fh,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            return LaunchResult(
                ok=True,
                tmux_session=None,
                run_dir=str(run_dir),
                message=f"Popen pid={proc.pid} -> {run_dir}",
            )
        except subprocess.CalledProcessError as exc:
            return LaunchResult(
                ok=False,
                tmux_session=None,
                run_dir=str(run_dir),
                message=f"tmux failed: {exc.stderr or exc}",
            )

    def sync_registry(self) -> str:
        runs = sorted(p.name for p in self.project.runs_root.glob("*") if p.is_dir())
        index = {
            "project": self.project.name,
            "runs_root": str(self.project.runs_root),
            "runs": runs,
            "synced_at": time.time(),
        }
        path = self.project.runs_root / "index.json"
        path.write_text(json.dumps(index, indent=2), encoding="utf-8")
        return f"wrote {path} n={len(runs)}"
