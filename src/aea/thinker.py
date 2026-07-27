"""Pi agent patrol — the only thinking path.

AEA is a skill/tool backend. A separate timer wakes **Pi**; if a previous Pi
session is still running when the next slot arrives, that slot is skipped.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aea.campaign import CampaignSpec
from aea.state import CampaignState
from aea.tokens import newest_session, record_patrol_tokens


@dataclass
class PatrolOutcome:
    status: str  # ran | skipped_busy | failed
    message: str
    exit_code: int | None = None


def append_llm_chat_log(path: Path, *, role: str, content: str, meta: dict[str, Any] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    header = f"\n{'=' * 72}\n[{ts}] role={role}"
    if meta:
        header += " " + " ".join(f"{k}={v}" for k, v in meta.items())
    header += "\n" + ("-" * 72) + "\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(header)
        fh.write(content.rstrip() + "\n")


def lock_path(report_dir: Path) -> Path:
    return report_dir / "pi_agent.lock"


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def is_pi_busy(report_dir: Path) -> tuple[bool, str]:
    path = lock_path(report_dir)
    if not path.exists():
        return False, ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        pid = int(data.get("pid", -1))
    except Exception:  # noqa: BLE001
        path.unlink(missing_ok=True)
        return False, ""
    if pid > 0 and _pid_alive(pid):
        started = data.get("started_at", "?")
        return True, f"pid={pid} started_at={started}"
    path.unlink(missing_ok=True)
    return False, ""


def acquire_lock(report_dir: Path) -> Path:
    path = lock_path(report_dir)
    path.write_text(
        json.dumps({"pid": os.getpid(), "started_at": time.strftime("%Y-%m-%dT%H:%M:%S")}, indent=2),
        encoding="utf-8",
    )
    return path


def release_lock(report_dir: Path) -> None:
    lock_path(report_dir).unlink(missing_ok=True)


def write_patrol_briefing(
    *,
    report_dir: Path,
    campaign_yaml: Path,
    spec: CampaignSpec,
    state: CampaignState | None,
) -> Path:
    think_dir = report_dir / "think"
    think_dir.mkdir(parents=True, exist_ok=True)
    path = think_dir / f"patrol_briefing_{int(time.time())}.md"
    lines = [
        f"# Pi Patrol Briefing — `{spec.name}`",
        "",
        f"- campaign_yaml: `{campaign_yaml}`",
        f"- records: `{report_dir}`",
        f"- objective: `{spec.objective.primary_metric}` (higher_is_better={spec.objective.higher_is_better})",
        f"- whitelist: `{spec.explore.whitelist}`",
        "",
        "## Your job (Pi agent)",
        "",
        "1. Read `status.md` and `state.json` under the records dir (use read tool).",
        "2. Call tool `aea_tick` on the campaign YAML to refresh metrics and fill idle GPUs.",
        "3. Analyze progress vs goal. Prefer unused whitelist knobs over only learning rates.",
        "4. If new config trials are warranted and budget allows, call `aea_enqueue` "
        "(you may enqueue **multiple** variants this wake — up to idle GPUs / "
        f"`explore.max_new_variants_per_tick`={spec.explore.max_new_variants_per_tick}). "
        "Prefer filling idle allowlisted GPUs in parallel rather than serial one-by-one.",
        "   - `from_run`: parent run_id",
        "   - `overrides`: whitelist key=value list",
        "   - `hypothesis`: short reason",
        "5. Call `aea_tick` again so queued work can launch on all idle GPUs.",
        "6. Append a short narrative conclusion (what you saw / what you changed).",
        "",
        "## Policy",
        "",
        "- Config-only (whitelist). Do not edit training source unless the user asked.",
        "- New attempt = new run. Do not kill mid-train.",
        "- Use the configured local/provider model from the environment; do not pick unrelated cloud models.",
        "- Training parallelism = fill idle GPUs in `gpus` allowlist.",
        "",
    ]
    if state is not None:
        lines.append("## Runs snapshot")
        lines.append("")
        for r in sorted(state.runs.values(), key=lambda x: x.created_at):
            best = r.metric.best if r.metric else None
            final = r.metric.final if r.metric else None
            lines.append(
                f"- `{r.run_id}` status={r.status} best={best} final={final} "
                f"next={r.next_action} run_dir={r.run_dir}"
            )
        lines.append("")
    status = report_dir / "status.md"
    if status.exists():
        lines.extend(["## status.md (head)", "", "```", *status.read_text(encoding="utf-8").splitlines()[:60], "```", ""])
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def run_pi_patrol_once(
    *,
    aea_root: Path,
    campaign_yaml: Path,
    spec: CampaignSpec,
    report_dir: Path,
    state: CampaignState | None,
    chat_log: Path,
    timeout_sec: int = 900,
) -> PatrolOutcome:
    """Wake Pi once. Skip if previous Pi lock is still held."""
    busy, detail = is_pi_busy(report_dir)
    if busy:
        msg = f"SKIPPED next patrol: previous Pi agent still running ({detail})"
        append_llm_chat_log(chat_log, role="system", content=msg, meta={"event": "skip_busy"})
        return PatrolOutcome(status="skipped_busy", message=msg)

    pi_sh = aea_root / "scripts" / "pi.sh"
    if not pi_sh.exists():
        return PatrolOutcome(status="failed", message=f"missing {pi_sh}")

    briefing = write_patrol_briefing(
        report_dir=report_dir, campaign_yaml=campaign_yaml, spec=spec, state=state
    )
    prompt = (
        f"You are the lab Pi agent for campaign `{spec.name}`.\n"
        f"Follow the briefing at: {briefing}\n"
        f"Campaign YAML: {campaign_yaml.resolve()}\n"
        f"Records dir: {report_dir}\n"
        "Use AEA skills/tools (aea_status, aea_tick, aea_enqueue, aea_gpu). "
        "Think like Cursor: read artifacts, decide, act, then summarize.\n"
    )
    append_llm_chat_log(
        chat_log,
        role="user",
        content=prompt,
        meta={"event": "patrol_start", "briefing": str(briefing)},
    )

    acquire_lock(report_dir)
    env = os.environ.copy()
    env["PI_CODING_AGENT_DIR"] = str(aea_root / ".pi" / "agent")
    env["PI_TELEMETRY"] = "0"
    env["PI_SKIP_VERSION_CHECK"] = "1"
    env["no_proxy"] = env.get("no_proxy", "127.0.0.1,localhost")
    env["NO_PROXY"] = env["no_proxy"]
    sessions_dir = report_dir / "think" / "pi_sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    before_sessions = {p.name for p in sessions_dir.glob("*.jsonl")}
    model = os.environ.get("AEA_LLM_MODEL") or os.environ.get("PI_MODEL") or getattr(spec.llm, "model", "") or ""
    provider = (
        os.environ.get("AEA_LLM_PROVIDER")
        or os.environ.get("PI_PROVIDER")
        or ""
    )
    cmd = [
        "bash",
        str(pi_sh),
        "--print",
        "--mode",
        "text",
        "--thinking",
        "medium",
        "--session-dir",
        str(sessions_dir),
        "--name",
        f"aea-patrol-{spec.name}",
    ]
    if model:
        cmd += ["--model", model]
    if provider:
        cmd += ["--provider", provider]
    cmd.append(prompt)
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(aea_root),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        raw = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        append_llm_chat_log(
            chat_log,
            role="assistant",
            content=raw if raw else "(empty pi output)",
            meta={"event": "patrol_end", "exit": proc.returncode},
        )
        (report_dir / "think" / f"patrol_result_{int(time.time())}.txt").write_text(
            raw, encoding="utf-8"
        )
        # Prefer session created during this patrol
        new_sessions = [
            p
            for p in sessions_dir.glob("*.jsonl")
            if p.name not in before_sessions
        ]
        session = (
            max(new_sessions, key=lambda p: p.stat().st_mtime)
            if new_sessions
            else newest_session(sessions_dir)
        )
        tok = record_patrol_tokens(
            report_dir=report_dir,
            campaign=spec.name,
            session_path=session,
            meta={"exit": proc.returncode, "status": "ran" if proc.returncode == 0 else "failed"},
        )
        last = tok.get("last_patrol") or {}
        append_llm_chat_log(
            chat_log,
            role="system",
            content=(
                f"token_usage patrol total={last.get('total', 0)} "
                f"in={last.get('input', 0)} out={last.get('output', 0)} "
                f"api_calls={last.get('api_calls', 0)} "
                f"campaign_total={tok.get('totals', {}).get('total', 0)}"
            ),
            meta={"event": "token_usage"},
        )
        return PatrolOutcome(
            status="ran" if proc.returncode == 0 else "failed",
            message=f"pi exit={proc.returncode} tokens={last.get('total', 0)}",
            exit_code=proc.returncode,
        )
    except subprocess.TimeoutExpired:
        msg = f"Pi patrol timed out after {timeout_sec}s"
        append_llm_chat_log(chat_log, role="system", content=msg, meta={"event": "patrol_timeout"})
        session = newest_session(sessions_dir)
        record_patrol_tokens(
            report_dir=report_dir,
            campaign=spec.name,
            session_path=session,
            meta={"status": "timeout"},
        )
        return PatrolOutcome(status="failed", message=msg)
    except Exception as exc:  # noqa: BLE001
        append_llm_chat_log(chat_log, role="system", content=str(exc), meta={"event": "patrol_error"})
        return PatrolOutcome(status="failed", message=str(exc))
    finally:
        release_lock(report_dir)
