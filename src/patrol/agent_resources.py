"""Freeze and verify the small, trusted resource set used by isolated Agent Skills."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from patrol.env import env_get
from patrol.session import AgentSpec, Plan
from patrol.skills import configure_skill_paths, get_skill
from patrol.skills.discovery import resolve_external_skill_roots, skill_source

AGENT_INSTRUCTIONS = "SKILL.md"
AGENT_EXTENSION = "pi/index.ts"
MAX_PACKAGE_FILES = 512
MAX_PACKAGE_BYTES = 32 * 1024 * 1024
AGENT_PROMPT_OVERHEAD_BYTES = 1024
MIN_AGENT_BRIEFING_BYTES = 1024
THINKING_LEVELS = frozenset({"off", "minimal", "low", "medium", "high", "xhigh", "max"})


class AgentIntegrityError(RuntimeError):
    """An approved Agent boundary no longer matches its frozen resources."""


def resolve_agent_spec(patrol_root: Path) -> AgentSpec:
    """Resolve Agent settings once, while the reviewable draft is created."""

    defaults: dict[str, Any] = {}
    settings = Path(patrol_root) / ".pi" / "settings.json"
    if settings.is_file():
        try:
            raw = json.loads(settings.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                defaults = raw
        except (OSError, json.JSONDecodeError):
            defaults = {}
    return AgentSpec(
        provider=str(
            env_get("PATROL_LLM_PROVIDER")
            or os.environ.get("PI_PROVIDER")
            or defaults.get("defaultProvider")
            or ""
        ).strip(),
        model=str(
            env_get("PATROL_LLM_MODEL")
            or os.environ.get("PI_MODEL")
            or defaults.get("defaultModel")
            or ""
        ).strip(),
        thinking=str(
            env_get("PATROL_LLM_THINKING") or os.environ.get("PI_THINKING") or "medium"
        ).strip(),
    )


def validate_agent_spec(agent: AgentSpec) -> list[str]:
    errors: list[str] = []
    if not agent.provider:
        errors.append("agent provider is required")
    if not agent.model:
        errors.append("agent model is required")
    if agent.thinking not in THINKING_LEVELS:
        errors.append(f"unsupported agent thinking level: {agent.thinking}")
    if agent.max_context_bytes < 4096 or agent.max_context_bytes > 262_144:
        errors.append("agent max_context_bytes must be between 4096 and 262144")
    return errors


def _canonical_hash(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _frozen_package(source: Path) -> list[dict[str, Any]]:
    """Freeze one deliberately small Skill package without guessing import graphs."""

    rows: list[dict[str, Any]] = []
    total = 0
    ignored = {".git", "__pycache__", ".pytest_cache"}
    for unresolved in sorted(source.rglob("*")):
        relative = unresolved.relative_to(source)
        if any(part in ignored for part in relative.parts):
            continue
        if unresolved.is_symlink():
            raise ValueError(f"Skill package must not contain symlinks: {unresolved}")
        if not unresolved.is_file():
            continue
        resolved = unresolved.resolve()
        if not _within(resolved, source):
            raise ValueError(f"Skill resource escapes its package: {unresolved}")
        size = resolved.stat().st_size
        total += size
        rows.append(
            {
                "relative": relative.as_posix(),
                "path": str(resolved),
                "sha256": _file_hash(resolved),
                "bytes": size,
            }
        )
        if len(rows) > MAX_PACKAGE_FILES or total > MAX_PACKAGE_BYTES:
            raise ValueError(
                f"Skill package exceeds {MAX_PACKAGE_FILES} files or {MAX_PACKAGE_BYTES} bytes"
            )
    return rows


def _package_member(
    source: Path,
    package_files: list[dict[str, Any]],
    relative: str,
    *,
    required: bool,
) -> dict[str, Any] | None:
    match = next((row for row in package_files if row["relative"] == relative), None)
    if match is None and required:
        raise ValueError(f"agent resource missing: {source / relative}")
    return dict(match) if match is not None else None


def _trusted_root(source: Path) -> Path | None:
    matches = [
        root.resolve() for root in resolve_external_skill_roots() if _within(source, root.resolve())
    ]
    if not matches:
        return None
    return max(matches, key=lambda root: len(root.parts))


def _frozen_task(plan: Plan) -> dict[str, Any]:
    """Return the human-approved task fields used to rebuild Agent context."""

    intent = plan.resolved_intent()
    return {
        "goal": intent.goal or plan.goal,
        "success_criteria": intent.success_criteria or plan.success_criteria,
        "notes": intent.notes or plan.notes,
        "intent": intent.to_dict(),
        "workdir": plan.workdir,
    }


def build_agent_lock(plan: Plan) -> dict[str, Any] | None:
    """Create the immutable approval record for Agent-enabled selected Skills."""

    selected: list[tuple[Any, Any]] = []
    for ref in plan.skills:
        skill = get_skill(ref.name)
        if skill.describe().agent_enabled:
            selected.append((ref, skill))
    if not selected:
        return None

    errors = validate_agent_spec(plan.agent)
    if errors:
        raise ValueError("; ".join(errors))

    frozen_skills: list[dict[str, Any]] = []
    resources: list[dict[str, Any]] = []
    tool_owners = 0
    for ref in plan.skills:
        skill = get_skill(ref.name)
        source_raw = skill_source(ref.name) or skill.describe().source
        if not source_raw:
            raise ValueError(f"Skill source is unknown: {ref.name}")
        source = Path(source_raw).resolve()
        if not source.is_dir():
            raise ValueError(f"Skill source is missing: {source}")
        package_files = _frozen_package(source)
        skill_file = _package_member(source, package_files, "skill.py", required=True)
        frozen_skills.append(
            {
                "name": ref.name,
                "source": str(source),
                "config_sha256": _canonical_hash(ref.config),
                "skill_file": skill_file,
                "package_files": package_files,
            }
        )
        if not skill.describe().agent_enabled:
            continue

        trusted = _trusted_root(source)
        if trusted is None:
            raise ValueError(f"Agent-enabled Skill is outside configured trusted roots: {source}")
        instructions = _package_member(
            source, package_files, AGENT_INSTRUCTIONS, required=True
        )
        extension = _package_member(
            source, package_files, AGENT_EXTENSION, required=False
        )
        if extension is not None:
            tool_owners += 1
        resources.append(
            {
                "name": ref.name,
                "source": str(source),
                "trusted_root": str(trusted),
                "instructions": instructions,
                "extension": extension,
            }
        )

    if tool_owners > 1:
        raise ValueError("at most one selected Skill may own a Pi extension")
    instruction_bytes = sum(int(row["instructions"]["bytes"]) for row in resources)
    if (
        instruction_bytes + AGENT_PROMPT_OVERHEAD_BYTES + MIN_AGENT_BRIEFING_BYTES
        > plan.agent.max_context_bytes
    ):
        raise ValueError("Agent instructions leave no bounded briefing context")

    schedule = {
        "initial_interval_sec": plan.schedule.initial_interval_sec,
        "min_interval_sec": plan.schedule.min_interval_sec,
        "max_interval_sec": plan.schedule.max_interval_sec,
        "policy": dict(plan.schedule.policy),
    }
    return {
        "version": 1,
        "task": _frozen_task(plan),
        "skills": frozen_skills,
        "resources": resources,
        "agent": plan.agent.to_dict(),
        "schedule": schedule,
        "budgets": plan.budgets.to_dict(),
    }


def verify_agent_lock(plan: Plan, lock: dict[str, Any]) -> None:
    """Fail closed if an approved Agent boundary changed before a tick or Pi call."""

    verify_frozen_files(lock)
    _verify_agent_lock_identity(plan, lock)


def _verify_agent_lock_identity(plan: Plan, lock: dict[str, Any]) -> None:
    if lock.get("version") != 1:
        raise AgentIntegrityError("unsupported agent lock version")
    if lock.get("agent") != plan.agent.to_dict():
        raise AgentIntegrityError("approved Agent settings changed")
    if lock.get("budgets") != plan.budgets.to_dict():
        raise AgentIntegrityError("approved budgets changed")
    if lock.get("task") != _frozen_task(plan):
        raise AgentIntegrityError("approved task changed")
    current_schedule = {
        "initial_interval_sec": plan.schedule.initial_interval_sec,
        "min_interval_sec": plan.schedule.min_interval_sec,
        "max_interval_sec": plan.schedule.max_interval_sec,
        "policy": dict(plan.schedule.policy),
    }
    if lock.get("schedule") != current_schedule:
        raise AgentIntegrityError("approved schedule changed")

    refs = {ref.name: ref for ref in plan.skills}
    frozen = list(lock.get("skills") or [])
    if set(refs) != {str(row.get("name")) for row in frozen}:
        raise AgentIntegrityError("selected Skills changed")
    for row in frozen:
        name = str(row["name"])
        get_skill(name)
        current_source = Path(skill_source(name)).resolve()
        if str(current_source) != row.get("source"):
            raise AgentIntegrityError(f"Skill source changed: {name}")
        if _canonical_hash(refs[name].config) != row.get("config_sha256"):
            raise AgentIntegrityError(f"Skill config changed: {name}")


def verify_frozen_files(lock: dict[str, Any]) -> None:
    """Verify approved files before importing or executing selected Skill code."""

    if lock.get("version") != 1:
        raise AgentIntegrityError("unsupported agent lock version")
    frozen: set[tuple[str, str]] = set()
    for row in list(lock.get("skills") or []):
        source = Path(str(row.get("source") or "")).resolve()
        package_files = list(row.get("package_files") or [])
        if not package_files:
            raise AgentIntegrityError(f"invalid frozen Skill package: {row.get('name')}")
        try:
            current_files = _frozen_package(source)
        except (OSError, ValueError) as error:
            raise AgentIntegrityError(
                f"approved Skill package is missing or invalid: {row.get('name')}: {error}"
            ) from error
        approved_by_name = {str(item.get("relative")): item for item in package_files}
        current_by_name = {str(item.get("relative")): item for item in current_files}
        if set(approved_by_name) != set(current_by_name):
            raise AgentIntegrityError(f"approved Skill package changed: {row.get('name')}")
        for relative, item in approved_by_name.items():
            if item != current_by_name[relative]:
                raise AgentIntegrityError(
                    f"approved resource changed: {row.get('name')}/{relative}"
                )
            path = Path(str(item.get("path") or "")).resolve()
            if not _within(path, source):
                raise AgentIntegrityError(f"Skill resource escaped package: {row.get('name')}")
            frozen.add((str(path), str(item.get("sha256") or "")))
    for row in list(lock.get("resources") or []):
        source = Path(str(row.get("source") or "")).resolve()
        trusted = Path(str(row.get("trusted_root") or "")).resolve()
        if not _within(source, trusted):
            raise AgentIntegrityError(
                f"Skill is no longer under its trusted root: {row.get('name')}"
            )
        _verify_frozen_member(
            row.get("instructions"), frozen, label=f"{row.get('name')}/SKILL.md"
        )
        extension = row.get("extension")
        if extension is not None:
            _verify_frozen_member(
                extension, frozen, label=f"{row.get('name')}/pi/index.ts"
            )


def _verify_frozen_member(
    raw: Any, frozen: set[tuple[str, str]], *, label: str
) -> None:
    if not isinstance(raw, dict):
        raise AgentIntegrityError(f"invalid frozen resource: {label}")
    identity = (str(Path(str(raw.get("path") or "")).resolve()), str(raw.get("sha256") or ""))
    if identity not in frozen:
        raise AgentIntegrityError(f"resource is outside frozen Skill package: {label}")


def isolated_pi_resource_args(lock: dict[str, Any]) -> list[str]:
    """Return only the explicitly frozen Skill resources for a Pi process."""

    args: list[str] = []
    for row in list(lock.get("resources") or []):
        instructions = row.get("instructions") or {}
        # Built-in file tools are disabled, so registering an on-demand Pi Skill
        # is not enough: inject the frozen instructions into the system prompt.
        args += ["--append-system-prompt", str(instructions["path"])]
        extension = row.get("extension")
        if extension:
            args += ["--extension", str(extension["path"])]
    return args


def frozen_agent_settings(lock: dict[str, Any]) -> dict[str, Any]:
    """Return validated frozen provider/model settings without exposing lock layout."""

    agent = lock.get("agent")
    if not isinstance(agent, dict):
        raise AgentIntegrityError("invalid frozen Agent settings")
    parsed = AgentSpec.from_dict(agent)
    errors = validate_agent_spec(parsed)
    if errors or parsed.to_dict() != agent:
        raise AgentIntegrityError("invalid frozen Agent settings")
    return parsed.to_dict()


def frozen_task(lock: dict[str, Any]) -> dict[str, Any]:
    """Return the validated human-approved task fields from an Agent lock."""

    task = lock.get("task")
    if not isinstance(task, dict):
        raise AgentIntegrityError("invalid frozen task")
    return dict(task)


def agent_briefing_limit(lock: dict[str, Any]) -> int:
    """Return the briefing share of the frozen total Agent context budget."""

    maximum = int(frozen_agent_settings(lock)["max_context_bytes"])
    instruction_bytes = sum(
        int((row.get("instructions") or {}).get("bytes") or 0)
        for row in list(lock.get("resources") or [])
    )
    limit = maximum - instruction_bytes - AGENT_PROMPT_OVERHEAD_BYTES
    if limit < MIN_AGENT_BRIEFING_BYTES:
        raise AgentIntegrityError("Agent instructions leave no bounded briefing context")
    return limit


def activate_frozen_skill_roots(lock: dict[str, Any]) -> None:
    """Merge approved roots into discovery before importing frozen Skill code."""

    verify_frozen_files(lock)
    _activate_verified_skill_roots(lock)


def activate_and_verify_agent_lock(plan: Plan, lock: dict[str, Any]) -> None:
    """Activate discovery and verify one lock with a single resource hash pass."""

    verify_frozen_files(lock)
    _activate_verified_skill_roots(lock)
    _verify_agent_lock_identity(plan, lock)


def _activate_verified_skill_roots(lock: dict[str, Any]) -> None:
    roots: list[Path] = []
    for row in list(lock.get("resources") or []):
        if not isinstance(row, dict) or not row.get("trusted_root"):
            raise AgentIntegrityError("invalid frozen trusted root")
        roots.append(Path(str(row["trusted_root"])).resolve())
    merged = [*resolve_external_skill_roots(), *roots]
    configure_skill_paths([str(path) for path in merged])
