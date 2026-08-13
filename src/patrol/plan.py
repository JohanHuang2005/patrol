"""Plan lifecycle: start / revise / approve from natural language."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from patrol.agent_resources import build_agent_lock, resolve_agent_spec
from patrol.changes import record_change
from patrol.defaults import apply_nl_budget_hints, propose_campaign_budgets
from patrol.session import Plan, SessionMeta, SessionStore, SkillRef
from patrol.skills import (
    draft_skill_configs,
    get_skill,
    list_skills,
    plan_skill_ref,
    suggest_skills,
)
from patrol.skills.base import CAP_CAMPAIGN, CAP_DOWNLOAD, CAP_PROJECT_ROOT, apply_nl_schedule_hints
from patrol.transcript import append_event

# Human-reviewed experiment fields: immutable after approve (patrol/enqueue cannot rewrite).
LOCKED_AFTER_APPROVE = frozenset({"whitelist", "objective", "gpus", "seed", "project_root"})
_POST_APPROVE_STATUSES = frozenset({"approved", "running", "stopped", "completed"})


def plan_start(
    patrol_root: Path,
    text: str,
    *,
    skills: list[str] | None = None,
    workdir: str | None = None,
    project_root: str | None = None,
    records_mode: str | None = None,
) -> SessionStore:
    store = SessionStore.create(patrol_root, title_hint=text[:48], records_mode=records_mode)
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

    chosen = [(s, 1.0) for s in skills] if skills else suggest_skills(text)

    ctx: dict[str, Any] = {"patrol_root": str(patrol_root)}
    if project_root:
        ctx["project_root"] = project_root
    if workdir:
        ctx["workdir"] = workdir

    skill_payloads = draft_skill_configs(text, [n for n, _ in chosen], ctx)
    agent = resolve_agent_spec(patrol_root)
    selected_agent_defaults: list[dict[str, Any]] = []
    for name, _ in chosen:
        provider = getattr(get_skill(name), "agent_defaults", None)
        if callable(provider):
            defaults = provider()
            if not isinstance(defaults, dict):
                raise ValueError(f"{name}.agent_defaults must return a mapping")
            selected_agent_defaults.append(dict(defaults))
    if selected_agent_defaults:
        if any(item != selected_agent_defaults[0] for item in selected_agent_defaults[1:]):
            raise ValueError("selected Agent Skills require conflicting Agent defaults")
        from patrol.session import AgentSpec

        agent = AgentSpec.from_dict(selected_agent_defaults[0])

    plan = Plan(
        goal=text.strip().split("\n")[0][:500],
        success_criteria=_default_success_criteria(text, [n for n, _ in chosen]),
        skills=[SkillRef(name=p["name"], config=p["config"]) for p in skill_payloads],
        agent=agent,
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
    from patrol.codex_bridge import bind_current_codex

    bind_current_codex(store)
    return store


def plan_revise(store: SessionStore, text: str, *, skills: list[str] | None = None) -> Plan:
    prev = store.load_plan()
    if prev is None:
        raise RuntimeError("no plan to revise")
    store.write_brief(text, append_revision=text)
    meta = store.load_meta()
    status = str(meta.status) if meta else "drafting"
    post_approve = status in _POST_APPROVE_STATUSES
    if post_approve and store.load_agent_lock() is not None:
        raise RuntimeError("approved Agent session is immutable; start a new session")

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

    ctx: dict[str, Any] = {"patrol_root": str(store.root)}
    prev_project = plan_skill_ref(prev, CAP_PROJECT_ROOT)
    if prev_project and prev_project.config.get("project_root"):
        ctx["project_root"] = prev_project.config["project_root"]

    payloads = draft_skill_configs(text, chosen_names, ctx)
    new_skills: list[SkillRef] = []
    prev_by_name = {s.name: s for s in prev.skills}
    ignored_locked: list[str] = []
    for p in payloads:
        name = p["name"]
        cfg = dict(p["config"])
        if name in prev_by_name:
            merged = dict(prev_by_name[name].config)
            for k, v in cfg.items():
                if post_approve and k in LOCKED_AFTER_APPROVE:
                    if not _locked_field_equal(merged.get(k), v):
                        ignored_locked.append(f"{name}.{k}")
                    continue
                if k == "gpus":
                    merged["gpus"] = list(v or [])
                elif v not in (None, "", [], {}):
                    merged[k] = v
            if post_approve:
                for k in LOCKED_AFTER_APPROVE:
                    if k in prev_by_name[name].config:
                        merged[k] = _copy_locked_value(prev_by_name[name].config[k])
            cfg = merged
        new_skills.append(SkillRef(name=name, config=cfg))

    plan = Plan(
        goal=text.strip().split("\n")[0][:500] or prev.goal,
        success_criteria=_default_success_criteria(text, chosen_names) or prev.success_criteria,
        skills=new_skills,
        schedule=prev.schedule,
        budgets=prev.budgets,
        agent=prev.agent,
        workdir=prev.workdir,
        notes=prev.notes,
        version=prev.version + 1,
    )
    apply_nl_schedule_hints(plan, text)
    apply_nl_budget_hints(plan, text)
    _sync_experiment_budgets(plan, text)

    # Post-approve: human-reviewed fields stay frozen; whitelist expansion is disabled.
    if post_approve:
        for ref in plan.skills:
            previous = prev_by_name.get(ref.name)
            prev_cfg = (previous.config if previous is not None else {}) or {}
            for k in LOCKED_AFTER_APPROVE:
                if k in prev_cfg:
                    ref.config[k] = _copy_locked_value(prev_cfg[k])

    warnings: list[str] = []
    if ignored_locked:
        uniq = sorted(set(ignored_locked))
        warnings.append(
            "ignored_locked_fields="
            + ",".join(uniq)
            + " (immutable after approve; use patrol_enqueue within whitelist "
            "or start a new session)"
        )
    for ref in plan.skills:
        warnings.extend(get_skill(ref.name).validate_config(ref.config))
    if warnings:
        plan.notes = (
            plan.notes + f"\n\nValidation warnings (v{plan.version}):\n- " + "\n- ".join(warnings)
        ).strip()

    if meta and not post_approve:
        meta.status = "drafting"
        store.save_meta(meta)
    store.save_plan(plan)
    if post_approve:
        # Sync frozen spec for non-locked skill fields; locked keys already restored above.
        store.freeze_spec_from_draft()
    append_event(store, role="user", content=text, event_type="plan_revise")
    if ignored_locked:
        record_change(
            store,
            kind="locked_fields_ignored",
            summary=f"ignored_locked_fields={sorted(set(ignored_locked))}",
            payload={"ignored": sorted(set(ignored_locked)), "status": status},
        )
    record_change(
        store,
        kind="plan_revision",
        summary=f"Revised plan to v{plan.version}",
        payload={"before": prev.to_dict(), "after": plan.to_dict()},
    )
    return plan


def _copy_locked_value(value: Any) -> Any:
    if isinstance(value, list):
        return list(value)
    if isinstance(value, dict):
        return dict(value)
    return value


def _locked_field_equal(prev: Any, new: Any) -> bool:
    """True if NL proposal matches the locked value (ignore empty NL proposals)."""
    if new in (None, "", [], {}):
        return True
    if isinstance(prev, list) and isinstance(new, list):
        return list(prev) == list(new)
    if isinstance(prev, dict) and isinstance(new, dict):
        return dict(prev) == dict(new)
    return prev == new


def plan_approve(store: SessionStore) -> Plan:
    plan = store.load_plan()
    if plan is None:
        raise RuntimeError("no plan")
    from patrol.schedule import DEFAULT_POLICY

    sch = plan.schedule
    if sch.current_interval_sec is None:
        sch.current_interval_sec = sch.initial_interval_sec
    if sch.next_wake_at is None:
        sch.next_wake_at = time.time()  # wake immediately on start
    if not sch.policy:
        sch.policy = dict(DEFAULT_POLICY)
    plan.schedule = sch
    errs: list[str] = []
    for ref in plan.skills:
        errs.extend(get_skill(ref.name).validate_config(ref.config))
    if not plan.skills:
        raise RuntimeError("cannot approve: no skills selected")
    if not plan.goal.strip():
        raise RuntimeError("cannot approve: empty goal")
    errs.extend(_validate_schedule_and_budgets(plan))
    if errs:
        raise RuntimeError("cannot approve: " + "; ".join(errs))
    try:
        agent_lock = build_agent_lock(plan)
    except ValueError as error:
        raise RuntimeError(f"cannot approve: {error}") from error

    meta = store.load_meta() or SessionMeta(
        session_id=store.session_id,
        status="drafting",
        created_at=time.time(),
        updated_at=time.time(),
    )
    meta.status = "approved"
    meta.approved_at = time.time()
    plan.schedule = sch
    store.approve_plan(plan, meta, agent_lock)
    # Materialize in-memory campaign (debug may export yaml)
    from patrol.skills import plan_skill_ref as _plan_skill_ref

    camp = _plan_skill_ref(plan, CAP_CAMPAIGN)
    if camp is not None:
        try:
            from patrol.skills.experiment.skill import build_campaign_spec

            build_campaign_spec(store, dict(camp.config))
        except ValueError:
            pass

    append_event(store, role="system", content="Plan approved", event_type="plan_approve")
    record_change(store, kind="plan_approve", summary="Plan approved", payload=plan.to_dict())
    return plan


def _validate_schedule_and_budgets(plan: Plan) -> list[str]:
    errors: list[str] = []
    schedule = plan.schedule
    if schedule.min_interval_sec <= 0:
        errors.append("schedule min_interval_sec must be positive")
    if schedule.max_interval_sec < schedule.min_interval_sec:
        errors.append("schedule max_interval_sec must be >= min_interval_sec")
    if schedule.initial_interval_sec <= 0:
        errors.append("schedule initial_interval_sec must be positive")
    if plan.budgets.max_wakeups <= 0:
        errors.append("budget max_wakeups must be positive")
    if plan.budgets.max_agent_decisions <= 0:
        errors.append("budget max_agent_decisions must be positive")
    if plan.budgets.max_wall_hours <= 0:
        errors.append("budget max_wall_hours must be positive")
    if plan.budgets.max_failures <= 0:
        errors.append("budget max_failures must be positive")
    return errors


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
    from patrol.tool_summary import summarize_plan

    return summarize_plan(plan_get(store), full=full)


def _default_success_criteria(text: str, skill_names: list[str]) -> str:
    from patrol.skills import skills_with_capability

    download_names = set(skills_with_capability(CAP_DOWNLOAD))
    campaign_names = set(skills_with_capability(CAP_CAMPAIGN))
    if download_names.intersection(skill_names):
        return "每次周期成功将服务器源文件拉到目标位置并通过校验；失败可重试并缩短巡检间隔。"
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
