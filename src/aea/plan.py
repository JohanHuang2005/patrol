"""Plan lifecycle: start / revise / approve from natural language."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from aea.session import Plan, SessionMeta, SessionStore, SkillRef
from aea.skills import draft_skill_configs, get_skill, list_skills, plan_skill_ref, suggest_skills
from aea.skills.base import CAP_CAMPAIGN, CAP_EXPLORE, CAP_PROJECT_ROOT, CAP_UPLOAD, apply_nl_schedule_hints
from aea.defaults import apply_nl_budget_hints, propose_campaign_budgets
from aea.transcript import append_event
from aea.changes import record_change
from aea.guardrails import apply_whitelist_expansion_to_plan
def plan_start(
    aea_root: Path,
    text: str,
    *,
    skills: list[str] | None = None,
    workdir: str | None = None,
    project_root: str | None = None,
    records_mode: str | None = None,
) -> SessionStore:
    store = SessionStore.create(aea_root, title_hint=text[:48], records_mode=records_mode)
    store.write_brief(text)
    now = time.time()
    meta = SessionMeta(
        session_id=store.session_id,
        status="drafting",
        created_at=now,
        updated_at=now,
        records_mode=store.records_mode,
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
    apply_nl_budget_hints(plan, text)
    _sync_experiment_budgets(plan, text)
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
    was_running = bool(meta and meta.status == "running")

    if skills:
        chosen_names = skills
    else:
        suggested = suggest_skills(text)
        if suggested and suggested[0][1] >= 0.2:
            chosen_names = [suggested[0][0]]
            if prev.skills and prev.skills[0].name == chosen_names[0]:
                chosen_names = [s.name for s in prev.skills]
        else:
            chosen_names = [s.name for s in prev.skills] or [suggest_skills(text)[0][0]]

    ctx: dict[str, Any] = {"aea_root": str(store.root)}
    prev_project = plan_skill_ref(prev, CAP_PROJECT_ROOT)
    if prev_project and prev_project.config.get("project_root"):
        ctx["project_root"] = prev_project.config["project_root"]

    payloads = draft_skill_configs(text, chosen_names, ctx)
    new_skills: list[SkillRef] = []
    prev_by_name = {s.name: s for s in prev.skills}
    for p in payloads:
        name = p["name"]
        cfg = dict(p["config"])
        if name in prev_by_name:
            merged = dict(prev_by_name[name].config)
            for k, v in cfg.items():
                if k == "gpus":
                    merged["gpus"] = list(v or [])
                elif v not in (None, "", [], {}):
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
    apply_nl_budget_hints(plan, text)
    _sync_experiment_budgets(plan, text)

    whitelist_expand_errors: list[str] = []
    if was_running:
        ref = plan_skill_ref(plan, CAP_EXPLORE)
        prev_exp = plan_skill_ref(prev, CAP_EXPLORE)
        if ref is not None:
            prev_wl = list((prev_exp.config.get("whitelist") if prev_exp else []) or [])
            new_wl = list(ref.config.get("whitelist") or [])
            proposed = [k for k in new_wl if k not in prev_wl]
            if proposed:
                _, errs = apply_whitelist_expansion_to_plan(plan, proposed, store=store)
                whitelist_expand_errors.extend(errs)
                if not errs:
                    record_change(
                        store,
                        kind="whitelist_expand",
                        summary=f"Auto-expanded whitelist: {proposed}",
                        payload={"added": proposed, "whitelist": ref.config.get("whitelist")},
                    )
                    try:
                        from aea.skills.experiment.skill import build_campaign_spec

                        build_campaign_spec(store, dict(ref.config))
                    except ValueError:
                        pass

    warnings: list[str] = list(whitelist_expand_errors)
    for ref in plan.skills:
        warnings.extend(get_skill(ref.name).validate_config(ref.config))
    if warnings:
        plan.notes = (plan.notes + f"\n\nValidation warnings (v{plan.version}):\n- " + "\n- ".join(warnings)).strip()

    if meta and not was_running:
        meta.status = "drafting"
        store.save_meta(meta)
    store.save_plan(plan)
    if was_running:
        # Keep frozen executable spec in sync after running revise (e.g. whitelist expand)
        store.freeze_spec_from_draft()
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
    store.freeze_spec_from_draft()
    # Materialize in-memory campaign (debug may export yaml)
    from aea.skills import plan_skill_ref as _plan_skill_ref

    camp = _plan_skill_ref(plan, CAP_CAMPAIGN)
    if camp is not None:
        try:
            from aea.skills.experiment.skill import build_campaign_spec

            build_campaign_spec(store, dict(camp.config))
        except ValueError:
            pass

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
        "records_mode": store.records_mode,
        "meta": meta.to_dict() if meta else None,
        "plan": plan.to_dict() if plan else None,
        "plan_md": store.render_plan_md() if plan else None,
        "available_skills": [s.__dict__ for s in list_skills()],
    }


def plan_get_for_cli(store: SessionStore, *, full: bool = False) -> dict[str, Any]:
    from aea.tool_summary import summarize_plan

    return summarize_plan(plan_get(store), full=full)


def _default_success_criteria(text: str, skill_names: list[str]) -> str:
    from aea.skills import skills_with_capability

    upload_names = set(skills_with_capability(CAP_UPLOAD))
    campaign_names = set(skills_with_capability(CAP_CAMPAIGN))
    if upload_names.intersection(skill_names):
        return "每次周期成功将指定文件传到目标位置并通过校验；失败可重试并缩短巡检间隔。"
    if campaign_names.intersection(skill_names):
        return "在预算内提升计划目标指标（或降低误差）；记录全部探索决策与对话。"
    return text.strip()[:300] or "完成用户描述的周期任务并留下可审计记录。"


def _selection_notes(chosen: list[tuple[str, float]]) -> str:
    parts = [f"{n} (score={sc:.2f})" for n, sc in chosen]
    return "Selected skills: " + ", ".join(parts)


def _sync_experiment_budgets(plan: Plan, nl: str) -> None:
    """Align campaign skill budgets with session plan budgets."""
    ref = plan_skill_ref(plan, CAP_CAMPAIGN)
    if ref is None:
        return
    ref.config["budgets"] = propose_campaign_budgets(nl, wall_hours=plan.budgets.max_wall_hours)
