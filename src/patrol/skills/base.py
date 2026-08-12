"""Skill protocol — domain logic plugs into the unified session runtime."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from patrol.session import Plan, SessionStore, SkillRef

# Capability tags — runtime looks these up instead of hardcoding skill names.
CAP_PROJECT_ROOT = "project_root"
CAP_CAMPAIGN = "campaign"
CAP_EXPLORE = "explore_supervision"
CAP_DOWNLOAD = "download"
# Alias for older plans/docs; prefer CAP_DOWNLOAD.
CAP_UPLOAD = CAP_DOWNLOAD


@dataclass
class SkillInfo:
    name: str
    title: str
    description: str
    keywords: list[str] = field(default_factory=list)
    # Declares what the skill provides so agent code can find it without name coupling.
    capabilities: list[str] = field(default_factory=list)
    # Filesystem path of the skill package (built-in or external); filled by registry.
    source: str = ""


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=dict)


@dataclass
class TriggerEvent:
    name: str
    detail: str = ""
    severity: str = "info"  # info | warning | critical


@runtime_checkable
class Skill(Protocol):
    def describe(self) -> SkillInfo: ...

    def draft_config(self, nl: str, ctx: dict[str, Any]) -> dict[str, Any]: ...

    def validate_config(self, config: dict[str, Any]) -> list[str]: ...

    def briefing(self, store: SessionStore, ref: SkillRef) -> str: ...

    def tools(self) -> list[ToolSpec]: ...

    def on_tick(self, store: SessionStore, ref: SkillRef) -> list[dict[str, Any]]: ...

    def triggers(self, store: SessionStore, ref: SkillRef) -> list[TriggerEvent]: ...

    def report_section(self, store: SessionStore, ref: SkillRef) -> str: ...

    def enrich_notify(
        self, store: SessionStore, ref: SkillRef, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Skill-specific mentor notify enrichment.

        Return a dict merged into the drain/notify payload. Common keys:

        - ``facts``: list[{\"name\",\"value\"}] prepended on Teams cards
        - ``summary_bits``: short phrases joined into the one-line summary
        - any other structured fields (e.g. ``experiment``, ``best_run``, ``download``)

        Skills that do not care about notify should return ``{}``.
        """
        ...


def score_skill_match(info: SkillInfo, nl: str) -> float:
    text = nl.lower()
    hits = 0
    for kw in info.keywords:
        if kw.lower() in text:
            hits += 1
    if hits == 0:
        return 0.0
    return hits / max(1, len(info.keywords))


def apply_nl_schedule_hints(plan: Plan, nl: str) -> None:
    """Best-effort parse of interval phrases into plan.schedule."""
    import re

    text = nl.lower()
    mapping = [
        (r"每\s*(\d+)\s*分钟", lambda m: int(m.group(1)) * 60),
        (r"every\s+(\d+)\s*min", lambda m: int(m.group(1)) * 60),
        (r"一刻钟|15\s*分钟|every\s*15", lambda _m: 900),
        (r"半小时|30\s*分钟", lambda _m: 1800),
        (r"每小时|every\s*hour|1\s*小时", lambda _m: 3600),
        (r"两小时|2\s*小时", lambda _m: 7200),
    ]
    for pat, fn in mapping:
        m = re.search(pat, text)
        if m:
            sec = int(fn(m))
            plan.schedule.initial_interval_sec = sec
            plan.schedule.current_interval_sec = sec
            break
