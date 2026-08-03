"""Unified session store — no kind fork; skills hang off the plan."""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


def _slug(text: str, max_len: int = 40) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return (s or "session")[:max_len]


@dataclass
class SkillRef:
    name: str
    config: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "config": dict(self.config)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SkillRef:
        return cls(name=str(data["name"]), config=dict(data.get("config") or {}))


@dataclass
class ScheduleSpec:
    initial_interval_sec: int = 3600
    min_interval_sec: int = 120
    max_interval_sec: int = 86400
    current_interval_sec: int | None = None
    next_wake_at: float | None = None
    last_wake_at: float | None = None
    policy: dict[str, Any] = field(default_factory=dict)
    adjust_log: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ScheduleSpec:
        data = data or {}
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


from aea.defaults import DEFAULT_SESSION_BUDGETS
from aea.timefmt import format_cst


@dataclass
class BudgetsSpec:
    max_wakeups: int = int(DEFAULT_SESSION_BUDGETS["max_wakeups"])
    max_wall_hours: float = float(DEFAULT_SESSION_BUDGETS["max_wall_hours"])
    max_failures: int = int(DEFAULT_SESSION_BUDGETS["max_failures"])

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> BudgetsSpec:
        data = data or {}
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class Plan:
    goal: str
    success_criteria: str
    skills: list[SkillRef] = field(default_factory=list)
    schedule: ScheduleSpec = field(default_factory=ScheduleSpec)
    budgets: BudgetsSpec = field(default_factory=BudgetsSpec)
    workdir: str | None = None
    notes: str = ""
    version: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "goal": self.goal,
            "success_criteria": self.success_criteria,
            "skills": [s.to_dict() for s in self.skills],
            "schedule": self.schedule.to_dict(),
            "budgets": self.budgets.to_dict(),
            "workdir": self.workdir,
            "notes": self.notes,
            "version": self.version,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Plan:
        skills = [SkillRef.from_dict(x) for x in (data.get("skills") or [])]
        return cls(
            goal=str(data.get("goal") or ""),
            success_criteria=str(data.get("success_criteria") or ""),
            skills=skills,
            schedule=ScheduleSpec.from_dict(data.get("schedule")),
            budgets=BudgetsSpec.from_dict(data.get("budgets")),
            workdir=data.get("workdir"),
            notes=str(data.get("notes") or ""),
            version=int(data.get("version") or 1),
        )

    def to_markdown(self) -> str:
        lines = [
            f"# Plan v{self.version} — 请人确认后再 approve",
            "",
            "_一次**监督任务**对应一个 session（`records/<session_id>/`）；内部运行规格见 `campaign.from_plan.yaml`。_",
            "",
            "## Goal",
            self.goal or "(empty)",
            "",
            "## Success criteria",
            self.success_criteria or "(empty)",
            "",
            "## Skills & proposed configs",
            "",
            "_以下配置由 skill 根据自然语言起草，请检查后 `aea plan revise` 或 `aea plan approve`。_",
            "",
        ]
        if not self.skills:
            lines.append("- (none selected)")
        for s in self.skills:
            lines.append(f"### Skill `{s.name}`")
            notes = (s.config or {}).get("proposal_notes")
            if notes:
                lines.append("")
                lines.append("**起草说明**")
                if isinstance(notes, dict):
                    for k, v in notes.items():
                        lines.append(f"- {k}: {v}")
                else:
                    lines.append(f"- {notes}")
            # highlight key fields for experiment
            if s.name == "experiment":
                obj = s.config.get("objective") or {}
                lines += [
                    "",
                    f"- **objective**: `{obj}`",
                    f"- **whitelist**（可调参数）: `{s.config.get('whitelist')}`",
                    f"- **project_whitelist_full**（项目允许全集）: `{s.config.get('project_whitelist_full')}`",
                    f"- **seed**: `{s.config.get('seed')}`",
                    f"- **gpus**: `{s.config.get('gpus')}`",
                    f"- **project_root**: `{s.config.get('project_root')}`",
                ]
            elif s.name == "upload":
                lines += [
                    "",
                    f"- **src**: `{s.config.get('src')}`",
                    f"- **dest**: `{s.config.get('dest')}`",
                    f"- **mode**: `{s.config.get('mode')}`",
                ]
            lines.append("")
            lines.append("<details><summary>raw config json</summary>")
            lines.append("")
            lines.append("```json")
            lines.append(json.dumps(s.config, ensure_ascii=False, indent=2))
            lines.append("```")
            lines.append("")
            lines.append("</details>")
            lines.append("")
        sch = self.schedule
        lines += [
            "## Schedule",
            f"- initial_interval_sec: {sch.initial_interval_sec}",
            f"- min/max: {sch.min_interval_sec} / {sch.max_interval_sec}",
            f"- current_interval_sec: {sch.current_interval_sec or sch.initial_interval_sec}",
            f"- policy: `{json.dumps(sch.policy, ensure_ascii=False)}`",
            "",
            "## Budgets",
            f"- max_wakeups: {self.budgets.max_wakeups}",
            f"- max_wall_hours: {self.budgets.max_wall_hours}",
            f"- max_failures: {self.budgets.max_failures}",
        ]
        if self.workdir:
            lines += ["", "## Workdir", self.workdir]
        if self.notes:
            lines += ["", "## Notes", self.notes]
        return "\n".join(lines) + "\n"


@dataclass
class SessionMeta:
    session_id: str
    status: str  # drafting | approved | running | stopped | completed
    created_at: float
    updated_at: float
    approved_at: float | None = None
    wakeups: int = 0
    failures: int = 0
    stopped_reason: str | None = None
    created_at_cst: str | None = None
    updated_at_cst: str | None = None
    approved_at_cst: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["created_at_cst"] = self.created_at_cst or format_cst(self.created_at)
        d["updated_at_cst"] = self.updated_at_cst or format_cst(self.updated_at)
        if self.approved_at is not None:
            d["approved_at_cst"] = self.approved_at_cst or format_cst(self.approved_at)
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SessionMeta:
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


class SessionStore:
    """Filesystem layout under records/<session_id>/."""

    def __init__(self, root: Path, session_id: str) -> None:
        self.root = Path(root).resolve()
        self.session_id = session_id
        self.dir = self.root / "records" / session_id

    @classmethod
    def create(cls, aea_root: Path, title_hint: str = "") -> SessionStore:
        sid = time.strftime("%Y%m%d-%H%M%S") + "-" + _slug(title_hint) + "-" + uuid.uuid4().hex[:6]
        store = cls(aea_root, sid)
        store.ensure()
        return store

    @classmethod
    def open(cls, aea_root: Path, session_id: str) -> SessionStore:
        store = cls(aea_root, session_id)
        if not store.dir.is_dir():
            raise FileNotFoundError(f"session not found: {store.dir}")
        return store

    def ensure(self) -> None:
        # Lean layout: only create the session root eagerly.
        # Optional dirs (think/, changes/, plan_history/, transcript_blobs/) are lazy.
        self.dir.mkdir(parents=True, exist_ok=True)

    def ensure_subdir(self, name: str) -> Path:
        path = self.dir / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def brief_path(self) -> Path:
        return self.dir / "brief.md"

    @property
    def plan_json_path(self) -> Path:
        return self.dir / "plan.json"

    @property
    def plan_md_path(self) -> Path:
        return self.dir / "plan.md"

    @property
    def meta_path(self) -> Path:
        return self.dir / "meta.json"

    @property
    def schedule_path(self) -> Path:
        return self.dir / "schedule.json"

    @property
    def state_path(self) -> Path:
        return self.dir / "state.json"

    @property
    def transcript_path(self) -> Path:
        return self.dir / "transcript.jsonl"

    @property
    def action_log_path(self) -> Path:
        return self.dir / "action_log.jsonl"

    @property
    def report_path(self) -> Path:
        return self.dir / "report.md"

    @property
    def report_txt_path(self) -> Path:
        return self.dir / "report.txt"

    def write_brief(self, text: str, *, append_revision: str | None = None) -> None:
        self.ensure()
        if append_revision and self.brief_path.exists():
            prev = self.brief_path.read_text(encoding="utf-8")
            body = (
                prev.rstrip()
                + f"\n\n---\n## Revision @ {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                + append_revision
                + "\n"
            )
        else:
            body = f"# Brief\n\n{text.rstrip()}\n"
        self.brief_path.write_text(body, encoding="utf-8")

    def load_plan(self) -> Plan | None:
        if not self.plan_json_path.exists():
            return None
        return Plan.from_dict(json.loads(self.plan_json_path.read_text(encoding="utf-8")))

    def save_plan(self, plan: Plan, *, snapshot: bool = True) -> None:
        self.ensure()
        payload = plan.to_dict()
        self.plan_json_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        self.plan_md_path.write_text(plan.to_markdown(), encoding="utf-8")
        self.save_schedule(plan.schedule)
        if snapshot:
            hist_dir = self.ensure_subdir("plan_history")
            hist = hist_dir / f"v{plan.version}_{int(time.time())}.json"
            hist.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def load_meta(self) -> SessionMeta | None:
        if not self.meta_path.exists():
            return None
        return SessionMeta.from_dict(json.loads(self.meta_path.read_text(encoding="utf-8")))

    def save_meta(self, meta: SessionMeta) -> None:
        self.ensure()
        meta.updated_at = time.time()
        meta.updated_at_cst = format_cst(meta.updated_at)
        if meta.created_at and not meta.created_at_cst:
            meta.created_at_cst = format_cst(meta.created_at)
        if meta.approved_at is not None:
            meta.approved_at_cst = format_cst(meta.approved_at)
        self.meta_path.write_text(
            json.dumps(meta.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def save_schedule(self, schedule: ScheduleSpec) -> None:
        self.ensure()
        self.schedule_path.write_text(
            json.dumps(schedule.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def load_schedule(self) -> ScheduleSpec:
        if self.schedule_path.exists():
            return ScheduleSpec.from_dict(json.loads(self.schedule_path.read_text(encoding="utf-8")))
        plan = self.load_plan()
        return plan.schedule if plan else ScheduleSpec()

    def append_jsonl(self, path: Path, row: dict[str, Any]) -> None:
        self.ensure()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
