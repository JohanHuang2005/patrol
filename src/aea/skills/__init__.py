"""Skill registry and NL-driven selection."""

from __future__ import annotations

from typing import Any

from aea.skills.base import Skill, SkillInfo, score_skill_match
from aea.skills.experiment.skill import ExperimentSkill
from aea.skills.upload.skill import UploadSkill

_REGISTRY: dict[str, Skill] | None = None


def _build_registry() -> dict[str, Skill]:
    skills: list[Skill] = [ExperimentSkill(), UploadSkill()]
    return {s.describe().name: s for s in skills}


def get_registry() -> dict[str, Skill]:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = _build_registry()
    return _REGISTRY


def get_skill(name: str) -> Skill:
    reg = get_registry()
    if name not in reg:
        raise KeyError(f"unknown skill: {name}; available={sorted(reg)}")
    return reg[name]


def list_skills() -> list[SkillInfo]:
    return [s.describe() for s in get_registry().values()]


def suggest_skills(nl: str, *, top_k: int = 2) -> list[tuple[str, float]]:
    scored: list[tuple[str, float]] = []
    for name, skill in get_registry().items():
        info = skill.describe()
        score = score_skill_match(info, nl)
        scored.append((name, score))
    scored.sort(key=lambda x: x[1], reverse=True)
    picked = [x for x in scored if x[1] > 0][:top_k]
    if not picked:
        # Default to experiment if nothing matches — user can revise.
        return [("experiment", 0.0)]
    return picked


def draft_skill_configs(nl: str, skill_names: list[str], ctx: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    ctx = ctx or {}
    out: list[dict[str, Any]] = []
    for name in skill_names:
        skill = get_skill(name)
        cfg = skill.draft_config(nl, ctx)
        out.append({"name": name, "config": cfg})
    return out
