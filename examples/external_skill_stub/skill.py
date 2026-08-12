"""Minimal external skill stub — drop this directory on PATROL_SKILL_PATHS."""

from __future__ import annotations

from typing import Any

from patrol.session import SessionStore, SkillRef
from patrol.skills.base import CAP_CAMPAIGN, CAP_PROJECT_ROOT, SkillInfo, ToolSpec, TriggerEvent


class StubExploreSkill:
    """Tiny campaign skill used in tests / as a customer template."""

    def describe(self) -> SkillInfo:
        return SkillInfo(
            name="stub-explore",
            title="Stub explore",
            description="Minimal external skill for plug-in discovery tests.",
            keywords=["stub-explore", "stub", "external"],
            capabilities=[CAP_PROJECT_ROOT, CAP_CAMPAIGN],
        )

    def draft_config(self, nl: str, ctx: dict[str, Any]) -> dict[str, Any]:
        root = ctx.get("project_root") or "examples/toy_project"
        return {
            "project_root": root,
            "adapter": "generic",
            "objective": {"primary_metric": "score", "higher_is_better": True},
            "gpus": [],
            "whitelist": ["lr", "width"],
            "seed": {"slug": "baseline", "variant": "default", "seed": 0, "overrides": []},
            "dry_launch": "干跑" in nl or "dry" in nl.lower(),
        }

    def validate_config(self, config: dict[str, Any]) -> list[str]:
        errs: list[str] = []
        if not config.get("project_root"):
            errs.append("project_root required")
        return errs

    def briefing(self, store: SessionStore, ref: SkillRef) -> str:
        return f"stub-explore session={store.session_id} project={ref.config.get('project_root')}"

    def tools(self) -> list[ToolSpec]:
        return []

    def on_tick(self, store: SessionStore, ref: SkillRef) -> list[dict[str, Any]]:
        return [{"type": "stub_tick", "session": store.session_id}]

    def triggers(self, store: SessionStore, ref: SkillRef) -> list[TriggerEvent]:
        return []

    def report_section(self, store: SessionStore, ref: SkillRef) -> str:
        return f"### stub-explore\n- project_root: `{ref.config.get('project_root')}`\n"

    def enrich_notify(
        self, store: SessionStore, ref: SkillRef, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return {}
