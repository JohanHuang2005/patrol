"""Plan lifecycle: start / revise / approve from natural language."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from aea.session import Plan, SessionMeta, SessionStore, SkillRef
from aea.skills import draft_skill_configs, get_skill, list_skills, suggest_skills
from aea.skills.base import apply_nl_schedule_hints
from aea.transcript import append_event
from aea.changes import record_change


def plan_start(
    aea_root: Path,
    text: str,
    *,
    skills: list[str] | None = None,
    workdir: str | None = None,
    project_root: str | None = None,
) -> SessionStore:
    store = SessionStore.create(aea_root, title_hint=text[:48])
    store.write_brief(text)
    now = time.time()
    meta = SessionMeta(
        session_id=store.session_id,
        status="drafting",
        created_at=now,
        updated_at=now,
    )
    store.save_meta(meta)

    if skills:
        chosen = [(s, 1.0) for s in skills]
    else:
        chosen = suggest_skills(text)

    ctx: dict[str, Any] = {"aea_root": str(aea_root)}
    if project_root:
        ctx["project_root"] = project_root
    if workdir:
        ctx["workdir"] = workdir

    skill_payloads = draft_skill_configs(text, [n for n, _ in chosen], ctx)
    plan = Plan(
        goal=text.strip().split("\n")[0][:500],
        success_criteria=_default_success_criteria(text, [n for n, _ in chosen]),
        skills=[SkillRef(name=p["name"], config=p["config"]) for p in skill_payloads],
        workdir=workdir,
        notes=_selection_notes(chosen),
        version=1,
    )
    apply_nl_schedule_hints(plan, text)
    # validate soft
    warnings: list[str] = []
    for ref in plan.skills:
        warnings.extend(get_skill(ref.name).validate_config(ref.config))
    if warnings:
        plan.notes = (plan.notes + "\n\nValidation warnings:\n- " + "\n- ".join(warnings)).strip()

    store.save_plan(plan)
    append_event(store, role="user", content=text, event_type="plan_start")
    append_event(
        store,
        role="system",
        content=f"Drafted plan with skills={[s.name for s in plan.skills]}",
        event_type="plan_draft",
        meta={"plan_version": plan.version, "warnings": warnings},
    )
    record_change(
        store,
        kind="plan_draft",
        summary=f"Created plan v1 skills={[s.name for s in plan.skills]}",
        payload=plan.to_dict(),
    )
    return store


def plan_revise(store: SessionStore, text: str, *, skills: list[str] | None = None) -> Plan:
    prev = store.load_plan()
    if prev is None:
        raise RuntimeError("no plan to revise")
    store.write_brief(text, append_revision=text)
    meta = store.load_meta()
    if meta and meta.status not in ("drafting", "approved"):
        # allow revise while drafting/approved before run; running sessions can still revise notes
        pass

    if skills:
        chosen_names = skills
    else:
        # keep existing skills unless NL strongly suggests otherwise
        suggested = suggest_skills(text)
        if suggested and suggested[0][1] >= 0.2:
            chosen_names = [suggested[0][0]]
            # keep previous if same family
            if prev.skills and prev.skills[0].name == chosen_names[0]:
                chosen_names = [s.name for s in prev.skills]
        else:
            chosen_names = [s.name for s in prev.skills] or [suggest_skills(text)[0][0]]

    ctx: dict[str, Any] = {"aea_root": str(store.root)}
    # seed ctx from previous configs
    for s in prev.skills:
        if s.name == "experiment" and s.config.get("project_root"):
            ctx["project_root"] = s.config["project_root"]

    payloads = draft_skill_configs(text, chosen_names, ctx)
    # merge: prefer new draft but keep explicit previous keys when new is empty
    new_skills: list[SkillRef] = []
    prev_by_name = {s.name: s for s in prev.skills}
    for p in payloads:
        name = p["name"]
        cfg = dict(p["config"])
        if name in prev_by_name:
            merged = dict(prev_by_name[name].config)
            for k, v in cfg.items():
                if v not in (None, "", [], {}):
                    merged[k] = v
            cfg = merged
        new_skills.append(SkillRef(name=name, config=cfg))

    plan = Plan(
        goal=text.strip().split("\n")[0][:500] or prev.goal,
        success_criteria=_default_success_criteria(text, chosen_names) or prev.success_criteria,
        skills=new_skills,
        schedule=prev.schedule,
        budgets=prev.budgets,
        workdir=prev.workdir,
        notes=prev.notes,
        version=prev.version + 1,
    )
    apply_nl_schedule_hints(plan, text)
    warnings: list[str] = []
    for ref in plan.skills:
        warnings.extend(get_skill(ref.name).validate_config(ref.config))
    if warnings:
        plan.notes = (plan.notes + f"\n\nValidation warnings (v{plan.version}):\n- " + "\n- ".join(warnings)).strip()

    if meta:
        meta.status = "drafting"
        store.save_meta(meta)
    store.save_plan(plan)
    append_event(store, role="user", content=text, event_type="plan_revise")
    record_change(
        store,
        kind="plan_revision",
        summary=f"Revised plan to v{plan.version}",
        payload={"before": prev.to_dict(), "after": plan.to_dict()},
    )
    return plan


def plan_approve(store: SessionStore) -> Plan:
    plan = store.load_plan()
    if plan is None:
        raise RuntimeError("no plan")
    errs: list[str] = []
    for ref in plan.skills:
        errs.extend(get_skill(ref.name).validate_config(ref.config))
    # soft approve: allow with warnings but block hard missing skills
    if not plan.skills:
        raise RuntimeError("cannot approve: no skills selected")
    if not plan.goal.strip():
        raise RuntimeError("cannot approve: empty goal")

    meta = store.load_meta() or SessionMeta(
        session_id=store.session_id,
        status="drafting",
        created_at=time.time(),
        updated_at=time.time(),
    )
    meta.status = "approved"
    meta.approved_at = time.time()
    store.save_meta(meta)

    sch = plan.schedule
    if sch.current_interval_sec is None:
        sch.current_interval_sec = sch.initial_interval_sec
    if sch.next_wake_at is None:
        sch.next_wake_at = time.time()  # wake immediately on start
    store.save_schedule(sch)
    plan.schedule = sch
    store.save_plan(plan, snapshot=True)

    append_event(store, role="system", content="Plan approved", event_type="plan_approve")
    record_change(store, kind="plan_approve", summary="Plan approved", payload=plan.to_dict())
    if errs:
        append_event(
            store,
            role="system",
            content="Approved with validation warnings: " + "; ".join(errs),
            event_type="plan_approve_warnings",
        )
    return plan


def plan_get(store: SessionStore) -> dict[str, Any]:
    plan = store.load_plan()
    meta = store.load_meta()
    return {
        "session_id": store.session_id,
        "dir": str(store.dir),
        "meta": meta.to_dict() if meta else None,
        "plan": plan.to_dict() if plan else None,
        "plan_md": store.plan_md_path.read_text(encoding="utf-8") if store.plan_md_path.exists() else None,
        "available_skills": [s.__dict__ for s in list_skills()],
    }


def _default_success_criteria(text: str, skill_names: list[str]) -> str:
    if "upload" in skill_names:
        return "每次周期成功将指定文件传到目标位置并通过校验；失败可重试并缩短巡检间隔。"
    if "experiment" in skill_names:
        return "在预算内提升计划目标指标（或降低误差）；记录全部探索决策与对话。"
    return text.strip()[:300] or "完成用户描述的周期任务并留下可审计记录。"


def _selection_notes(chosen: list[tuple[str, float]]) -> str:
    parts = [f"{n} (score={sc:.2f})" for n, sc in chosen]
    return "Selected skills: " + ", ".join(parts)
