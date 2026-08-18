"""Tests for token optimization helpers (briefing digest, summaries, token usage)."""

from __future__ import annotations

import json
from pathlib import Path

from patrol.briefing_digest import (
    build_explore_history,
    experiment_status_digest,
    format_experiment_briefing_block,
)
from patrol.plan import plan_get_for_cli
from patrol.runtime import build_briefing, summarize_tick_result
from patrol.session import SessionMeta, SessionStore, SkillRef
from patrol.token_usage import record_patrol_usage
from patrol.tool_summary import summarize_plan, summarize_tick


def _minimal_store(tmp_path: Path) -> SessionStore:
    root = tmp_path
    (root / "scripts").mkdir()
    (root / "scripts" / "patrol.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (root / ".pi").mkdir()
    store = SessionStore.create(root, title_hint="token-opt-test")
    meta = SessionMeta(session_id=store.session_id, status="running", created_at=1.0, updated_at=1.0)
    store.save_meta(meta)
    from patrol.session import Plan

    plan = Plan(
        goal="test goal",
        success_criteria="test criteria",
        skills=[
            SkillRef(
                name="experiment",
                config={
                    "project_root": "examples/toy",
                    "objective": {"primary_metric": "score", "higher_is_better": True},
                    "whitelist": ["lr"],
                    "gpus": [0],
                    "seed": {"slug": "baseline", "variant": "default", "seed": 0},
                    "proposal_notes": {"review_hint": "should be hidden when approved"},
                },
            )
        ],
    )
    store.save_plan(plan)
    store.write_brief("phase2: first enqueue max_optimizer_steps=2500 then 5000")
    store.state_path.write_text(
        json.dumps(
            {
                "name": "test",
                "started_at": 1.0,
                "llm_calls": 0,
                "launched_runs": 1,
                "stopped": False,
                "stopped_reason": None,
                "queue_order": [],
                "frozen_budgets": None,
                "runs": {
                    "run_a": {
                        "run_id": "run_a",
                        "status": "done",
                        "label": "a",
                        "run_dir": None,
                        "gpu": 0,
                        "tmux_session": None,
                        "pid": None,
                        "launch": None,
                        "metric": {
                            "step": 1,
                            "primary": 0.9,
                            "best": 0.9,
                            "final": 0.89,
                            "updated_at": 2.0,
                            "source": "x",
                            "extras": {},
                        },
                        "trend": "flat",
                        "next_action": "await_pi",
                        "last_metric_at": 2.0,
                        "created_at": 1.0,
                        "updated_at": 2.0,
                        "terminal_reason": None,
                        "explored_from": None,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    return store


def test_briefing_omits_proposal_notes_when_approved(tmp_path: Path):
    store = _minimal_store(tmp_path)
    ref = store.load_plan().skills[0]
    block = format_experiment_briefing_block(store, ref, approved=True)
    assert "proposal_notes" not in block
    assert "Ops digest" in block
    assert "await_pi" in block
    assert "status.md (head)" not in block


def test_briefing_includes_proposal_notes_when_drafting(tmp_path: Path):
    store = _minimal_store(tmp_path)
    meta = store.load_meta()
    meta.status = "drafting"
    store.save_meta(meta)
    ref = store.load_plan().skills[0]
    block = format_experiment_briefing_block(store, ref, approved=False)
    assert "proposal_notes" in block


def test_build_briefing_does_not_inline_status_md(tmp_path: Path):
    store = _minimal_store(tmp_path)
    status = store.dir / "status.md"
    status.write_text("# Campaign Status\n" + ("filler line\n" * 80), encoding="utf-8")
    briefing = build_briefing(store)
    assert "status.md (head)" not in briefing
    assert "Ops digest" in briefing
    assert "filler line" not in briefing
    assert "## Original brief" in briefing
    assert "phase2: first enqueue max_optimizer_steps=2500 then 5000" in briefing


def test_plan_and_tick_summaries():
    full_plan = {
        "session_id": "s1",
        "dir": "/tmp/s1",
        "meta": {"status": "running"},
        "plan": {"goal": "g", "skills": [{"name": "experiment", "config": {"whitelist": ["lr"]}}]},
        "plan_md": "# long md",
        "available_skills": [],
    }
    summary = summarize_plan(full_plan, full=False)
    assert summary["session_id"] == "s1"
    assert "available_skills" not in summary
    assert summarize_plan(full_plan, full=True) == full_plan

    tick = {
        "session_id": "s1",
        "wakeups": 3,
        "actions": [{"type": "launch", "run_id": "r1"}],
        "triggers": [{"name": "run_finished"}],
        "pi": {"status": "ran", "token_usage": {"total": 1200}},
        "briefing_path": "/tmp/b.md",
        "status": "running",
    }
    slim = summarize_tick(tick, full=False)
    assert slim["actions_count"] == 1
    assert slim["pi_token_total"] == 1200
    assert summarize_tick_result(tick, full=False)["action_types"] == ["launch"]


def test_plan_get_for_cli_summary(tmp_path: Path):
    store = _minimal_store(tmp_path)
    slim = plan_get_for_cli(store, full=False)
    assert slim["goal"] == "test goal"
    assert "available_skills" not in slim


def test_ensure_token_usage_summary_without_patrol(tmp_path: Path):
    from patrol.token_usage import ensure_token_usage_summary

    store = SessionStore.create(tmp_path, title_hint="tok-sum", records_mode="debug")
    meta = SessionMeta(session_id=store.session_id, status="running", created_at=1.0, updated_at=1.0, records_mode="debug")
    store.save_meta(meta)
    path = ensure_token_usage_summary(store)
    assert path.exists()
    summary = json.loads(path.read_text(encoding="utf-8"))
    assert summary["totals"]["total"] == 0
    assert summary["session_id"] == store.session_id


def test_token_usage_record_and_dedupe(tmp_path: Path):
    store = SessionStore.create(tmp_path, title_hint="tok-dedupe", records_mode="debug")
    meta = SessionMeta(session_id=store.session_id, status="running", created_at=1.0, updated_at=1.0, records_mode="debug")
    store.save_meta(meta)
    rows = [
        {
            "ts": "2026-07-30T01:00:00.000Z",
            "model": "local-model",
            "provider": "local-llm",
            "input": 100,
            "output": 20,
            "cache_read": 0,
            "cache_write": 0,
            "total": 120,
            "session_file": "/tmp/s.jsonl",
        }
    ]
    first = record_patrol_usage(store, rows, patrol_ts=1000.0)
    second = record_patrol_usage(store, rows, patrol_ts=1001.0)
    assert first["new_api_calls"] == 1
    assert second["new_api_calls"] == 0
    summary = json.loads((store.debug_dir / "token_usage_summary.json").read_text(encoding="utf-8"))
    assert summary["totals"]["total"] == 120
    assert summary["totals"]["api_calls"] == 1


def test_experiment_status_digest(tmp_path: Path):
    store = _minimal_store(tmp_path)
    ref = store.load_plan().skills[0]
    digest = experiment_status_digest(store, ref)
    assert digest["await_pi"][0]["run_id"] == "run_a"
    assert digest["best_run"]["best"] == 0.9
    assert digest["explore_history"] is not None
    assert digest["explore_history"]["baseline"]["run_id"] == "run_a"
    assert digest["explore_history"]["global_best"]["best"] == 0.9


def test_explore_history_includes_config_effect_and_hypothesis(tmp_path: Path):
    store = _minimal_store(tmp_path)
    ref = store.load_plan().skills[0]
    run_dir = tmp_path / "run_b"
    run_dir.mkdir()
    (run_dir / "result_summary.json").write_text(
        json.dumps(
            {
                "best": 0.7,
                "config": {"lr": 0.01, "batch_size": 64, "epochs": 50, "extra": 1},
            }
        ),
        encoding="utf-8",
    )
    state = json.loads(store.state_path.read_text(encoding="utf-8"))
    state["runs"]["run_b"] = {
        "run_id": "run_b",
        "status": "done",
        "label": "explore",
        "run_dir": str(run_dir),
        "gpu": 0,
        "tmux_session": None,
        "pid": None,
        "launch": {"overrides": ["lr=0.01"]},
        "metric": {
            "step": 1,
            "primary": 0.7,
            "best": 0.7,
            "final": 0.7,
            "updated_at": 3.0,
            "source": "x",
            "extras": {},
        },
        "trend": "flat",
        "next_action": "monitor",
        "last_metric_at": 3.0,
        "created_at": 2.0,
        "updated_at": 3.0,
        "finished_at": 3.0,
        "finished_at_cst": "2026-08-04 10:00:00 CST",
        "terminal_reason": "ok",
        "explored_from": "run_a",
        "explore_direction": "lr",
        "reference_metric": 0.9,
        "explore_outcome_recorded": True,
    }
    state["explore_dirs"] = {
        "lr": {
            "trials": 1,
            "consecutive_failures": 1,
            "last_worse": True,
            "last_best": 0.7,
            "last_reference": 0.9,
        }
    }
    store.state_path.write_text(json.dumps(state), encoding="utf-8")
    from patrol.events import append_journal

    append_journal(
        store.dir,
        kind="trial",
        payload={
            "action": "enqueue",
            "run_id": "run_a",
            "child_run_id": "run_b",
            "hypothesis": "Lower lr should beat baseline",
            "overrides": ["lr=0.01"],
            "direction": "lr",
        },
    )

    from patrol.state import CampaignState

    hist = build_explore_history(
        store,
        CampaignState.from_dict(json.loads(store.state_path.read_text(encoding="utf-8"))),
        ref,
    )
    assert hist["baseline"]["best"] == 0.9
    assert hist["global_best"]["run_id"] == "run_a"
    trial = next(t for t in hist["trials"] if t["run_id"] == "run_b")
    assert trial["overrides"] == ["lr=0.01"]
    assert trial["effective"] == {"lr": 0.01}  # whitelist=["lr"] only
    assert trial["delta_vs_baseline"] == -0.2
    assert trial["outcome"] == "worse"
    assert trial["hypothesis"] == "Lower lr should beat baseline"
    assert any(d["direction"] == "lr" and d["consecutive_failures"] == 1 for d in hist["direction_stats"])

    block = format_experiment_briefing_block(store, ref, approved=True)
    assert "Explore history (config → effect)" in block
    assert "lr=0.01" in block
    assert "Read Original brief + `explore_history` before enqueue" in block
    assert "patrol_queue_cancel" in block
    assert "do not inherit parent overrides" in block
