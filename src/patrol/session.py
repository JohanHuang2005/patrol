"""Unified session store — session.json / runtime.json / journal.jsonl SSOT."""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from fcntl import LOCK_EX, LOCK_UN, flock
from pathlib import Path
from typing import Any

from patrol.defaults import DEFAULT_SESSION_BUDGETS
from patrol.records_mode import NORMAL, resolve_create_mode
from patrol.timefmt import format_cst


def _slug(text: str, max_len: int = 40) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return (s or "session")[:max_len]


# Semantic-only keys that must not live inside executable skill config.
_SEMANTIC_CONFIG_KEYS = frozenset(
    {"proposal_notes", "project_whitelist_full", "campaign_yaml", "review_hint"}
)


@contextmanager
def session_action_lock(store: SessionStore) -> Iterator[None]:
    """Serialize a Session's externally visible actions with stop requests."""

    path = Path(store.dir) / "action.lock"
    with path.open("a", encoding="utf-8") as handle:
        flock(handle.fileno(), LOCK_EX)
        try:
            yield
        finally:
            flock(handle.fileno(), LOCK_UN)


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


@dataclass
class BudgetsSpec:
    max_wakeups: int = int(DEFAULT_SESSION_BUDGETS["max_wakeups"])
    max_agent_decisions: int = int(DEFAULT_SESSION_BUDGETS["max_agent_decisions"])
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
class AgentSpec:
    provider: str = ""
    model: str = ""
    thinking: str = "medium"
    max_context_bytes: int = 32_768

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> AgentSpec:
        data = data or {}
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class PlanIntent:
    """Semantic layer — human-readable; runner does not consume these fields."""

    goal: str = ""
    success_criteria: str = ""
    notes: str = ""
    proposal_notes: dict[str, Any] = field(default_factory=dict)
    review_checklist: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "goal": self.goal,
            "success_criteria": self.success_criteria,
            "notes": self.notes,
            "proposal_notes": dict(self.proposal_notes or {}),
            "review_checklist": list(self.review_checklist or []),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> PlanIntent:
        data = data or {}
        notes = data.get("proposal_notes") or {}
        if not isinstance(notes, dict):
            notes = {"text": notes}
        return cls(
            goal=str(data.get("goal") or ""),
            success_criteria=str(data.get("success_criteria") or ""),
            notes=str(data.get("notes") or ""),
            proposal_notes=dict(notes),
            review_checklist=[str(x) for x in (data.get("review_checklist") or [])],
        )


def strip_semantic_config(config: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Split executable config from semantic keys. Returns (exec_cfg, semantic)."""
    exec_cfg: dict[str, Any] = {}
    semantic: dict[str, Any] = {}
    for k, v in (config or {}).items():
        if k in _SEMANTIC_CONFIG_KEYS:
            semantic[k] = v
        else:
            exec_cfg[k] = v
    return exec_cfg, semantic


@dataclass
class Plan:
    goal: str
    success_criteria: str
    skills: list[SkillRef] = field(default_factory=list)
    schedule: ScheduleSpec = field(default_factory=ScheduleSpec)
    budgets: BudgetsSpec = field(default_factory=BudgetsSpec)
    agent: AgentSpec = field(default_factory=AgentSpec)
    workdir: str | None = None
    notes: str = ""
    version: int = 1
    intent: PlanIntent | None = None

    def resolved_intent(self) -> PlanIntent:
        if self.intent is not None:
            return self.intent
        proposal: dict[str, Any] = {}
        checklist: list[str] = []
        for s in self.skills:
            notes = (s.config or {}).get("proposal_notes")
            if isinstance(notes, dict):
                proposal.update(notes)
                hint = notes.get("review_hint")
                if hint:
                    checklist.append(str(hint))
        return PlanIntent(
            goal=self.goal,
            success_criteria=self.success_criteria,
            notes=self.notes,
            proposal_notes=proposal,
            review_checklist=checklist,
        )

    def to_dict(self) -> dict[str, Any]:
        intent = self.resolved_intent()
        skills_out: list[dict[str, Any]] = []
        for s in self.skills:
            exec_cfg, _ = strip_semantic_config(s.config)
            skills_out.append({"name": s.name, "config": exec_cfg})
        return {
            "goal": intent.goal or self.goal,
            "success_criteria": intent.success_criteria or self.success_criteria,
            "skills": skills_out,
            "schedule": self.schedule.to_dict(),
            "budgets": self.budgets.to_dict(),
            "agent": self.agent.to_dict(),
            "workdir": self.workdir,
            "notes": intent.notes or self.notes,
            "version": self.version,
            "intent": intent.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Plan:
        skills = [SkillRef.from_dict(x) for x in (data.get("skills") or [])]
        intent_raw = data.get("intent")
        intent = PlanIntent.from_dict(intent_raw) if intent_raw is not None else None
        if intent is None:
            intent = PlanIntent(
                goal=str(data.get("goal") or ""),
                success_criteria=str(data.get("success_criteria") or ""),
                notes=str(data.get("notes") or ""),
            )
        return cls(
            goal=str(data.get("goal") or intent.goal or ""),
            success_criteria=str(data.get("success_criteria") or intent.success_criteria or ""),
            skills=skills,
            schedule=ScheduleSpec.from_dict(data.get("schedule")),
            budgets=BudgetsSpec.from_dict(data.get("budgets")),
            agent=AgentSpec.from_dict(data.get("agent")),
            workdir=data.get("workdir"),
            notes=str(data.get("notes") or intent.notes or ""),
            version=int(data.get("version") or 1),
            intent=intent,
        )

    def to_markdown(self) -> str:
        intent = self.resolved_intent()
        lines = [
            f"# Plan v{self.version} — 请人确认后再 approve",
            "",
            "_一次**监督任务**对应一个 session（`records/<session_id>/`）；"
            "可执行契约见 `session.json` 的 `spec`。_",
            "",
            "## Goal",
            intent.goal or self.goal or "(empty)",
            "",
            "## Success criteria",
            intent.success_criteria or self.success_criteria or "(empty)",
            "",
            "## Skills & proposed configs",
            "",
            "_以下为可执行 draft_spec；语义说明见 intent.proposal_notes。请检查后 approve。_",
            "",
        ]
        if not self.skills:
            lines.append("- (none selected)")
        for s in self.skills:
            lines.append(f"### Skill `{s.name}`")
            notes = (
                intent.proposal_notes
                if s.name == "experiment"
                else (s.config or {}).get("proposal_notes")
            )
            if notes:
                lines.append("")
                lines.append("**起草说明**")
                if isinstance(notes, dict):
                    for k, v in notes.items():
                        lines.append(f"- {k}: {v}")
                else:
                    lines.append(f"- {notes}")
            if s.config.get("project_root") is not None or s.config.get("whitelist") is not None:
                obj = s.config.get("objective") or {}
                lines += [
                    "",
                    f"- **objective**: `{obj}`",
                    f"- **whitelist**（可调参数）: `{s.config.get('whitelist')}`",
                    f"- **seed**: `{s.config.get('seed')}`",
                    f"- **gpus**: `{s.config.get('gpus')}`",
                    f"- **project_root**: `{s.config.get('project_root')}`",
                    f"- **hardware**: `{s.config.get('hardware')}`",
                    f"- **explore**: `{s.config.get('explore')}`",
                ]
            elif s.config.get("src") is not None or s.name in ("download", "upload"):
                lines += [
                    "",
                    f"- **src**: `{s.config.get('src')}`",
                    f"- **dest**: `{s.config.get('dest')}`",
                    f"- **mode**: `{s.config.get('mode')}`",
                ]
            lines.append("")
            lines.append("<details><summary>raw executable config json</summary>")
            lines.append("")
            lines.append("```json")
            lines.append(json.dumps(s.config, ensure_ascii=False, indent=2))
            lines.append("```")
            lines.append("")
            lines.append("</details>")
            lines.append("")
        if intent.review_checklist:
            lines += ["## Review checklist", ""]
            for item in intent.review_checklist:
                lines.append(f"- {item}")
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
            f"- max_agent_decisions: {self.budgets.max_agent_decisions}",
            f"- max_wall_hours: {self.budgets.max_wall_hours}",
            f"- max_failures: {self.budgets.max_failures}",
            "",
            "## Agent",
            f"- provider: `{self.agent.provider}`",
            f"- model: `{self.agent.model}`",
            f"- thinking: `{self.agent.thinking}`",
            f"- max_context_bytes: {self.agent.max_context_bytes}",
        ]
        if self.workdir:
            lines += ["", "## Workdir", self.workdir]
        if intent.notes or self.notes:
            lines += ["", "## Notes", intent.notes or self.notes]
        return "\n".join(lines) + "\n"


@dataclass
class SessionMeta:
    session_id: str
    status: str  # drafting | approved | running | stopped | completed
    created_at: float
    updated_at: float
    approved_at: float | None = None
    wakeups: int = 0
    agent_decisions: int = 0
    failures: int = 0
    stopped_reason: str | None = None
    created_at_cst: str | None = None
    updated_at_cst: str | None = None
    approved_at_cst: str | None = None
    records_mode: str = NORMAL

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
    """Filesystem layout under records/<session_id>/ (new SSOT only)."""

    def __init__(self, root: Path, session_id: str) -> None:
        self.root = Path(root).resolve()
        self.session_id = session_id
        self.dir = self.root / "records" / session_id
        self._records_mode: str | None = None

    @classmethod
    def create(
        cls,
        patrol_root: Path,
        title_hint: str = "",
        *,
        records_mode: str | None = None,
    ) -> SessionStore:
        sid = time.strftime("%Y%m%d-%H%M%S") + "-" + _slug(title_hint) + "-" + uuid.uuid4().hex[:6]
        store = cls(patrol_root, sid)
        store.ensure()
        store._records_mode = resolve_create_mode(records_mode)
        return store

    @classmethod
    def open(cls, patrol_root: Path, session_id: str) -> SessionStore:
        store = cls(patrol_root, session_id)
        if not store.dir.is_dir():
            raise FileNotFoundError(f"session not found: {store.dir}")
        if not store.session_path.exists():
            raise FileNotFoundError(
                f"session.json missing (new layout required): {store.session_path}"
            )
        return store

    def ensure(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)

    def ensure_subdir(self, name: str) -> Path:
        path = self.dir / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def session_path(self) -> Path:
        return self.dir / "session.json"

    @property
    def runtime_path(self) -> Path:
        return self.dir / "runtime.json"

    @property
    def journal_path(self) -> Path:
        return self.dir / "journal.jsonl"

    @property
    def state_path(self) -> Path:
        """Engine hot state — runtime.json."""
        return self.runtime_path

    @property
    def debug_dir(self) -> Path:
        return self.dir / "debug"

    @property
    def report_path(self) -> Path:
        return self.dir / "report.md"

    @property
    def action_log_path(self) -> Path:
        return self.dir / "action_log.jsonl"

    @property
    def records_mode(self) -> str:
        if self._records_mode:
            return self._records_mode
        doc = self._load_session_doc()
        mode = str((doc or {}).get("records_mode") or NORMAL)
        self._records_mode = mode
        return mode

    @property
    def is_debug(self) -> bool:
        from patrol.records_mode import is_debug_mode

        return is_debug_mode(self.records_mode)

    def _load_session_doc(self) -> dict[str, Any] | None:
        if not self.session_path.exists():
            return None
        return json.loads(self.session_path.read_text(encoding="utf-8"))

    def _write_session_doc(self, doc: dict[str, Any]) -> None:
        self.ensure()
        doc["updated_at"] = time.time()
        doc["updated_at_cst"] = format_cst(doc["updated_at"])
        if doc.get("created_at") and not doc.get("created_at_cst"):
            doc["created_at_cst"] = format_cst(float(doc["created_at"]))
        if doc.get("approved_at") is not None:
            doc["approved_at_cst"] = format_cst(float(doc["approved_at"]))
        tmp = self.session_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.session_path)

    def _empty_doc(self) -> dict[str, Any]:
        now = time.time()
        return {
            "session_id": self.session_id,
            "records_mode": self._records_mode or NORMAL,
            "status": "drafting",
            "created_at": now,
            "updated_at": now,
            "approved_at": None,
            "wakeups": 0,
            "agent_decisions": 0,
            "failures": 0,
            "stopped_reason": None,
            "brief": "",
            "intent": PlanIntent().to_dict(),
            "schedule": ScheduleSpec().to_dict(),
            "budgets": BudgetsSpec().to_dict(),
            "agent": AgentSpec().to_dict(),
            "agent_lock": None,
            "skills": [],
            "draft_spec": {},
            "spec": {},
            "workdir": None,
            "version": 1,
            "notes": "",
            "goal": "",
            "success_criteria": "",
        }

    def write_brief(self, text: str, *, append_revision: str | None = None) -> None:
        doc = self._load_session_doc() or self._empty_doc()
        if append_revision and doc.get("brief"):
            prev = str(doc["brief"]).rstrip()
            body = (
                prev
                + f"\n\n---\n## Revision @ {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                + append_revision
                + "\n"
            )
        else:
            body = f"# Brief\n\n{text.rstrip()}\n"
        doc["brief"] = body
        self._write_session_doc(doc)

    def load_brief(self) -> str:
        doc = self._load_session_doc()
        return str((doc or {}).get("brief") or "")

    def load_plan(self) -> Plan | None:
        doc = self._load_session_doc()
        if doc is None:
            return None
        status = str(doc.get("status") or "drafting")
        # Prefer frozen spec after approve for skill configs
        skills_raw = list(doc.get("skills") or [])
        draft_spec = dict(doc.get("draft_spec") or {})
        frozen = dict(doc.get("spec") or {})
        use_spec = (
            frozen
            if status in ("approved", "running", "stopped", "completed") and frozen
            else draft_spec
        )
        skills: list[SkillRef] = []
        if use_spec:
            # Preserve skill order from skills list when present
            names = [str(x.get("name")) for x in skills_raw if x.get("name")]
            if not names:
                names = list(use_spec.keys())
            for name in names:
                cfg = dict(use_spec.get(name) or {})
                if not cfg:
                    # fall back to skills[].config
                    for x in skills_raw:
                        if x.get("name") == name:
                            cfg = dict(x.get("config") or {})
                            break
                skills.append(SkillRef(name=name, config=cfg))
        else:
            skills = [SkillRef.from_dict(x) for x in skills_raw]
        intent = PlanIntent.from_dict(doc.get("intent"))
        return Plan(
            goal=str(doc.get("goal") or intent.goal or ""),
            success_criteria=str(doc.get("success_criteria") or intent.success_criteria or ""),
            skills=skills,
            schedule=ScheduleSpec.from_dict(doc.get("schedule")),
            budgets=BudgetsSpec.from_dict(doc.get("budgets")),
            agent=AgentSpec.from_dict(doc.get("agent")),
            workdir=doc.get("workdir"),
            notes=str(doc.get("notes") or intent.notes or ""),
            version=int(doc.get("version") or 1),
            intent=intent,
        )

    def save_plan(self, plan: Plan, *, snapshot: bool = True) -> None:
        doc = self._load_session_doc() or self._empty_doc()
        intent = plan.resolved_intent()
        # Pull proposal_notes out of skill configs into intent
        for s in plan.skills:
            exec_cfg, semantic = strip_semantic_config(s.config)
            s.config = exec_cfg
            pn = semantic.get("proposal_notes")
            if isinstance(pn, dict):
                intent.proposal_notes.update(pn)
                hint = pn.get("review_hint")
                if hint and str(hint) not in intent.review_checklist:
                    intent.review_checklist.append(str(hint))
        draft_spec = {s.name: dict(s.config) for s in plan.skills}
        doc.update(
            {
                "goal": intent.goal or plan.goal,
                "success_criteria": intent.success_criteria or plan.success_criteria,
                "notes": intent.notes or plan.notes,
                "intent": intent.to_dict(),
                "schedule": plan.schedule.to_dict(),
                "budgets": plan.budgets.to_dict(),
                "agent": plan.agent.to_dict(),
                "skills": [{"name": s.name, "config": dict(s.config)} for s in plan.skills],
                "draft_spec": draft_spec,
                "workdir": plan.workdir,
                "version": plan.version,
            }
        )
        # Keep frozen spec in sync when still drafting (clear) or when skills names change.
        # After approve, runtime skill state (e.g. download last_status) must update `spec`
        # because load_plan prefers frozen spec over draft_spec.
        if doc.get("status") == "drafting":
            doc["spec"] = {}
        elif doc.get("status") in {"approved", "running", "stopped", "completed"}:
            doc["spec"] = draft_spec
        self._write_session_doc(doc)
        if snapshot and self.is_debug:
            hist_dir = self.ensure_subdir("debug") / "plan_history"
            hist_dir.mkdir(parents=True, exist_ok=True)
            hist = hist_dir / f"v{plan.version}_{int(time.time())}.json"
            hist.write_text(
                json.dumps(plan.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )

    def freeze_spec_from_draft(self) -> None:
        """Copy draft_spec → spec at approve time."""
        doc = self._load_session_doc() or self._empty_doc()
        draft = dict(doc.get("draft_spec") or {})
        if not draft:
            draft = {
                str(x["name"]): dict(x.get("config") or {})
                for x in (doc.get("skills") or [])
                if x.get("name")
            }
        doc["spec"] = draft
        self._write_session_doc(doc)

    def load_meta(self) -> SessionMeta | None:
        doc = self._load_session_doc()
        if doc is None:
            return None
        return SessionMeta(
            session_id=str(doc.get("session_id") or self.session_id),
            status=str(doc.get("status") or "drafting"),
            created_at=float(doc.get("created_at") or time.time()),
            updated_at=float(doc.get("updated_at") or time.time()),
            approved_at=doc.get("approved_at"),
            wakeups=int(doc.get("wakeups") or 0),
            agent_decisions=int(doc.get("agent_decisions") or 0),
            failures=int(doc.get("failures") or 0),
            stopped_reason=doc.get("stopped_reason"),
            created_at_cst=doc.get("created_at_cst"),
            updated_at_cst=doc.get("updated_at_cst"),
            approved_at_cst=doc.get("approved_at_cst"),
            records_mode=str(doc.get("records_mode") or self._records_mode or NORMAL),
        )

    def save_meta(self, meta: SessionMeta) -> None:
        doc = self._load_session_doc() or self._empty_doc()
        meta.updated_at = time.time()
        meta.updated_at_cst = format_cst(meta.updated_at)
        if meta.created_at and not meta.created_at_cst:
            meta.created_at_cst = format_cst(meta.created_at)
        if meta.approved_at is not None:
            meta.approved_at_cst = format_cst(meta.approved_at)
        doc.update(
            {
                "session_id": meta.session_id,
                "status": meta.status,
                "created_at": meta.created_at,
                "updated_at": meta.updated_at,
                "approved_at": meta.approved_at,
                "wakeups": meta.wakeups,
                "agent_decisions": meta.agent_decisions,
                "failures": meta.failures,
                "stopped_reason": meta.stopped_reason,
                "created_at_cst": meta.created_at_cst,
                "updated_at_cst": meta.updated_at_cst,
                "approved_at_cst": meta.approved_at_cst,
                "records_mode": meta.records_mode or doc.get("records_mode") or NORMAL,
            }
        )
        self._records_mode = str(doc["records_mode"])
        self._write_session_doc(doc)

    def save_agent_lock(self, lock: dict[str, Any] | None) -> None:
        doc = self._load_session_doc() or self._empty_doc()
        doc["agent_lock"] = lock
        self._write_session_doc(doc)

    def approve_plan(
        self,
        plan: Plan,
        meta: SessionMeta,
        agent_lock: dict[str, Any] | None,
    ) -> None:
        """Atomically persist the approved plan and its optional Agent boundary."""

        doc = self._load_session_doc() or self._empty_doc()
        approved = plan.to_dict()
        skills = list(approved["skills"])
        spec = {str(row["name"]): dict(row.get("config") or {}) for row in skills}
        meta.updated_at = time.time()
        doc.update(
            {
                **approved,
                **meta.to_dict(),
                "skills": skills,
                "draft_spec": spec,
                "spec": spec,
                "agent_lock": agent_lock,
            }
        )
        self._records_mode = meta.records_mode
        self._write_session_doc(doc)

    def load_agent_lock(self) -> dict[str, Any] | None:
        doc = self._load_session_doc()
        raw = (doc or {}).get("agent_lock")
        return dict(raw) if isinstance(raw, dict) else None

    def save_schedule(self, schedule: ScheduleSpec) -> None:
        doc = self._load_session_doc() or self._empty_doc()
        doc["schedule"] = schedule.to_dict()
        # Keep plan.schedule view consistent if skills present
        self._write_session_doc(doc)

    def load_schedule(self) -> ScheduleSpec:
        doc = self._load_session_doc()
        if doc and doc.get("schedule"):
            return ScheduleSpec.from_dict(doc.get("schedule"))
        plan = self.load_plan()
        return plan.schedule if plan else ScheduleSpec()

    def render_plan_md(self) -> str:
        plan = self.load_plan()
        return plan.to_markdown() if plan else ""

    def append_jsonl(self, path: Path, row: dict[str, Any]) -> None:
        self.ensure()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    # --- deprecated path aliases (CLI/tests may still reference names) ---
    @property
    def plan_md_path(self) -> Path:
        """Virtual: plan.md is not persisted; callers should use render_plan_md()."""
        return self.dir / "plan.md"

    @property
    def brief_path(self) -> Path:
        return self.session_path

    @property
    def plan_json_path(self) -> Path:
        return self.session_path

    @property
    def meta_path(self) -> Path:
        return self.session_path

    @property
    def schedule_path(self) -> Path:
        return self.session_path

    @property
    def transcript_path(self) -> Path:
        return self.debug_dir / "transcript.jsonl"

    @property
    def report_txt_path(self) -> Path:
        return self.dir / "report.md"
