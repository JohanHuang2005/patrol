"""Agent guardrails — whitelist-only config changes and project boundary."""

from __future__ import annotations

import re
from pathlib import Path

from patrol.contract import ProjectContract, load_project_contract
from patrol.session import Plan, SessionStore

_INJECTION_PATTERNS = (
    re.compile(r"[;&|`$]"),
    re.compile(r"\.\./"),
    re.compile(r"^/", re.MULTILINE),
)


def get_project_boundary(store: SessionStore) -> Path | None:
    """Absolute experiment project root from approved plan, if any."""
    from patrol.skills import plan_skill_ref
    from patrol.skills.base import CAP_PROJECT_ROOT

    plan = store.load_plan()
    ref = plan_skill_ref(plan, CAP_PROJECT_ROOT)
    if ref is None:
        return None
    root = ref.config.get("project_root")
    if not root:
        return None
    p = Path(str(root))
    if not p.is_absolute():
        p = (store.root / p).resolve()
    return p


def load_project_contract_for_store(store: SessionStore) -> ProjectContract | None:
    boundary = get_project_boundary(store)
    if boundary is None or not boundary.is_dir():
        return None
    try:
        return load_project_contract(boundary)
    except (FileNotFoundError, ValueError, OSError):
        return None


def _parse_override_line(line: str) -> tuple[str, str] | None:
    line = line.strip()
    if not line or "=" not in line:
        return None
    key, val = line.split("=", 1)
    return key.strip(), val.strip()


def _reject_injection(value: str) -> bool:
    for pat in _INJECTION_PATTERNS:
        if pat.search(value):
            return True
    return False


def filter_whitelist_overrides(overrides: list[str], whitelist: list[str]) -> list[str]:
    allowed: list[str] = []
    allowed_keys = set(whitelist)
    for line in overrides:
        parsed = _parse_override_line(line)
        if parsed is None:
            continue
        key, val = parsed
        if key not in allowed_keys:
            continue
        if _reject_injection(val) or _reject_injection(key):
            continue
        allowed.append(f"{key}={val}")
    return allowed


def validate_overrides(
    overrides: list[str],
    explore_whitelist: list[str],
    *,
    project: ProjectContract | None = None,
) -> tuple[list[str], list[str]]:
    """Return (allowed overrides, rejection reasons)."""
    reasons: list[str] = []
    if project and project.whitelist:
        explore_set = set(explore_whitelist)
        bad = [k for k in explore_set if k not in project.whitelist]
        if bad:
            reasons.append(f"explore whitelist not in project contract: {bad}")

    allowed: list[str] = []
    allowed_keys = set(explore_whitelist)
    for line in overrides:
        parsed = _parse_override_line(line)
        if parsed is None:
            reasons.append(f"invalid override line: {line!r}")
            continue
        key, val = parsed
        if key not in allowed_keys:
            reasons.append(f"key not in explore whitelist: {key}")
            continue
        if project and project.whitelist and key not in project.whitelist:
            reasons.append(f"key not in project whitelist: {key}")
            continue
        if _reject_injection(val) or _reject_injection(key):
            reasons.append(f"rejected unsafe override: {key}={val}")
            continue
        allowed.append(f"{key}={val}")
    return allowed, reasons


def apply_whitelist_expansion(
    current: list[str],
    proposed: list[str],
    project_whitelist_full: list[str],
) -> tuple[list[str], list[str]]:
    """Merge proposed keys into current whitelist if subset of project contract."""
    full = set(project_whitelist_full or [])
    errors: list[str] = []
    merged = list(dict.fromkeys(current))
    for key in proposed:
        if key in merged:
            continue
        if full and key not in full:
            errors.append(f"cannot expand whitelist: {key} not in project contract")
            continue
        merged.append(key)
    return merged, errors


def apply_whitelist_expansion_to_plan(
    plan: Plan,
    proposed_keys: list[str],
    store: SessionStore | None = None,
) -> tuple[list[str], list[str]]:
    """Update explore skill whitelist on plan; return (new_whitelist, errors)."""
    from patrol.skills import plan_skill_ref
    from patrol.skills.base import CAP_EXPLORE

    ref = plan_skill_ref(plan, CAP_EXPLORE)
    if ref is None:
        return [], ["no explore/campaign skill on plan"]
    cfg = ref.config
    current = list(cfg.get("whitelist") or [])
    full = list(cfg.get("project_whitelist_full") or [])
    if not full and store is not None:
        contract = load_project_contract_for_store(store)
        if contract is not None:
            full = list(contract.whitelist or [])
    new_wl, errors = apply_whitelist_expansion(current, proposed_keys, full)
    if not errors:
        cfg["whitelist"] = new_wl
    return new_wl, errors
