"""Skill/agent decoupling: discovery, capabilities, skill-owned defaults."""

from __future__ import annotations

from pathlib import Path

from patrol.campaign import HardwareConfig, load_campaign
from patrol.skills import get_registry, plan_skill_ref, reset_registry, skills_with_capability
from patrol.skills.base import CAP_CAMPAIGN, CAP_DOWNLOAD, CAP_PROJECT_ROOT
from patrol.skills.experiment.defaults import DEFAULT_HARDWARE, DEFAULT_SANITY
from patrol.skills.experiment.skill import ExperimentSkill, _guess_project_root, materialize_campaign
from patrol.session import Plan, SessionStore, SkillRef


def test_auto_discovers_builtin_skills():
    reset_registry()
    reg = get_registry()
    assert "experiment" in reg
    assert "download" in reg
    assert "upload" not in reg


def test_capabilities_declared():
    assert "experiment" in skills_with_capability(CAP_CAMPAIGN)
    assert "experiment" in skills_with_capability(CAP_PROJECT_ROOT)
    assert "download" in skills_with_capability(CAP_DOWNLOAD)


def test_plan_skill_ref_by_capability():
    plan = Plan(
        goal="g",
        success_criteria="c",
        skills=[SkillRef(name="experiment", config={"project_root": "examples/toy_project"})],
    )
    ref = plan_skill_ref(plan, CAP_PROJECT_ROOT)
    assert ref is not None
    assert ref.config["project_root"] == "examples/toy_project"


def test_guess_project_root_scans_contract(tmp_path: Path):
    """No hardcoded example names — discover via patrol.project.yaml."""
    examples = tmp_path / "examples"
    proj = examples / "my_custom_task"
    proj.mkdir(parents=True)
    (proj / "patrol.project.yaml").write_text(
        "patrol_version: 1\nname: my-custom\nprimary_metric: score\nwhitelist: [lr]\n",
        encoding="utf-8",
    )
    assert _guess_project_root("请监督 my_custom_task 训练", tmp_path) == "examples/my_custom_task"
    assert _guess_project_root("examples/my_custom_task 调参", tmp_path) == "examples/my_custom_task"


def test_draft_config_includes_skill_policy(tmp_path: Path):
    examples = tmp_path / "examples" / "demo"
    examples.mkdir(parents=True)
    (examples / "patrol.project.yaml").write_text(
        "patrol_version: 1\nname: demo\nprimary_metric: val_acc\nhigher_is_better: true\n"
        "whitelist: [lr, batch_size]\n",
        encoding="utf-8",
    )
    skill = ExperimentSkill()
    cfg = skill.draft_config("监督 examples/demo，提高准确率", {"patrol_root": str(tmp_path)})
    assert cfg["project_root"] == "examples/demo"
    assert cfg["hardware"]["idle_mem_mb"] == DEFAULT_HARDWARE["idle_mem_mb"]
    assert "lr" in cfg["sanity_bounds"]
    assert cfg["explore"]["quiet_sec"] == 180
    assert cfg["budgets"]["max_runs"] >= 1


def test_materialize_campaign_writes_hardware(tmp_path: Path):
    root = tmp_path / "patrol"
    root.mkdir()
    store = SessionStore.create(root, title_hint="t")
    cfg = {
        "project_root": "examples/x",
        "objective": {"primary_metric": "score", "higher_is_better": True},
        "gpus": [],
        "whitelist": ["lr"],
        "seed": {"slug": "b", "variant": "d", "seed": 0, "overrides": []},
        "budgets": {"max_runs": 10, "max_llm_calls": 20, "max_wall_hours": 24},
        "hardware": dict(DEFAULT_HARDWARE),
        "sanity_bounds": {k: list(v) for k, v in DEFAULT_SANITY.items()},
        "explore": {"quiet_sec": 120, "stall_sec": 600, "max_new_variants_per_tick": 1},
        "patrol": {"interval_sec": 60, "timeout_sec": 120},
    }
    path = materialize_campaign(store, cfg)
    spec = load_campaign(path)
    assert isinstance(spec.hardware, HardwareConfig)
    assert spec.hardware.idle_mem_mb == DEFAULT_HARDWARE["idle_mem_mb"]
    assert "lr" in spec.sanity_bounds
    assert spec.explore.quiet_sec == 120
    assert spec.patrol.interval_sec == 60
