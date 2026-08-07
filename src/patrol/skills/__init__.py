"""Skill registry — auto-discovered plugins + NL-driven selection."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from patrol.skills.base import (
    CAP_CAMPAIGN,
    CAP_EXPLORE,
    CAP_PROJECT_ROOT,
    CAP_UPLOAD,
    Skill,
    SkillInfo,
    score_skill_match,
)
from patrol.skills.discovery import discover_skill_instances

if TYPE_CHECKING:
    from patrol.session import Plan, SkillRef

_REGISTRY: dict[str, Skill] | None = None


def _build_registry() -> dict[str, Skill]:
    skills = discover_skill_instances()
    return {s.describe().name: s for s in skills}


def get_registry() -> dict[str, Skill]:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = _build_registry()
    return _REGISTRY


def reset_registry() -> None:
    """Test helper — force re-discovery on next access."""
    global _REGISTRY
    _REGISTRY = None


def get_skill(name: str) -> Skill:
    reg = get_registry()
    if name not in reg:
        raise KeyError(f"unknown skill: {name}; available={sorted(reg)}")
    return reg[name]


def list_skills() -> list[SkillInfo]:
    return [s.describe() for s in get_registry().values()]


def skills_with_capability(capability: str) -> list[str]:
    """Return registered skill names that declare ``capability``."""
    out: list[str] = []
    for name, skill in get_registry().items():
        caps = list(skill.describe().capabilities or [])
        if capability in caps:
            out.append(name)
    return out


def plan_skill_ref(plan: Plan | None, capability: str) -> SkillRef | None:
    """First plan skill that provides ``capability`` (order preserved)."""
    if plan is None:
        return None
    names = set(skills_with_capability(capability))
    if not names:
        # Capability registry empty: map well-known capabilities to built-in skills.
        fallback = {
            CAP_PROJECT_ROOT: "experiment",
            CAP_CAMPAIGN: "experiment",
            CAP_EXPLORE: "experiment",
            CAP_UPLOAD: "upload",
        }.get(capability)
        if fallback:
            names = {fallback}
    for ref in plan.skills:
        if ref.name in names:
            return ref
    return None


def suggest_skills(nl: str, *, top_k: int = 2) -> list[tuple[str, float]]:
    scored: list[tuple[str, float]] = []
    for name, skill in get_registry().items():
        info = skill.describe()
        score = score_skill_match(info, nl)
        scored.append((name, score))
    scored.sort(key=lambda x: x[1], reverse=True)
    picked = [x for x in scored if x[1] > 0][:top_k]
    if not picked:
        # Prefer a campaign skill if present; else first registered skill.
        campaigns = skills_with_capability(CAP_CAMPAIGN)
        if campaigns:
            return [(campaigns[0], 0.0)]
        names = sorted(get_registry())
        return [(names[0], 0.0)] if names else []
    return picked


def draft_skill_configs(nl: str, skill_names: list[str], ctx: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    ctx = ctx or {}
    out: list[dict[str, Any]] = []
    for name in skill_names:
        skill = get_skill(name)
        cfg = skill.draft_config(nl, ctx)
        out.append({"name": name, "config": cfg})
    return out
