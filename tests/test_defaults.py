"""Tests for default / NL-parsed budgets."""

from __future__ import annotations

from patrol.defaults import DEFAULT_CAMPAIGN_BUDGETS, apply_nl_budget_hints, propose_campaign_budgets
from patrol.session import Plan, ScheduleSpec


def test_default_campaign_budgets_increased():
    assert DEFAULT_CAMPAIGN_BUDGETS["max_wall_hours"] >= 96
    assert DEFAULT_CAMPAIGN_BUDGETS["max_runs"] >= 96
    assert DEFAULT_CAMPAIGN_BUDGETS["max_llm_calls"] >= 512


def test_propose_campaign_budgets_four_days():
    b = propose_campaign_budgets("监督 cifar，4天，长跑")
    assert b["max_wall_hours"] == 96


def test_apply_nl_budget_hints_wakeups():
    plan = Plan(goal="g", success_criteria="c", schedule=ScheduleSpec(initial_interval_sec=900))
    apply_nl_budget_hints(plan, "每15分钟，跑3天")
    assert plan.budgets.max_wall_hours == 72
    assert plan.budgets.max_wakeups >= 72 * 4  # 15min intervals
