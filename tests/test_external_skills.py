"""External skill roots, --skill binding, secondary metrics, normal journal gating."""

from __future__ import annotations

import json
from pathlib import Path

from patrol.events import append_journal, journal_enabled, journal_path
from patrol.plan import plan_start
from patrol.skills import configure_skill_paths, get_registry, list_skills, reset_registry
from patrol.skills.discovery import resolve_external_skill_roots, set_extra_skill_roots
from patrol.skills.experiment.skill import ExperimentSkill, _propose_objective


def test_external_skill_discovered(tmp_path: Path, monkeypatch):
    root = tmp_path / "ext_skills"
    skill_dir = root / "stub_explore_pkg"
    skill_dir.mkdir(parents=True)
    (skill_dir / "skill.py").write_text(
        '''
from patrol.skills.base import CAP_CAMPAIGN, SkillInfo, ToolSpec, TriggerEvent

class HelloSkill:
    def describe(self):
        return SkillInfo(
            name="hello-ext",
            title="Hello",
            description="external hello",
            keywords=["hello-ext"],
            capabilities=[CAP_CAMPAIGN],
        )
    def draft_config(self, nl, ctx):
        return {"project_root": "examples/toy_project", "objective": {"primary_metric": "score", "higher_is_better": True}, "whitelist": ["lr"], "gpus": [], "seed": {"slug": "b", "variant": "d", "seed": 0, "overrides": []}}
    def validate_config(self, config):
        return []
    def briefing(self, store, ref):
        return "hi"
    def tools(self):
        return []
    def on_tick(self, store, ref):
        return [{"type": "hello"}]
    def triggers(self, store, ref):
        return []
    def report_section(self, store, ref):
        return "hello"
''',
        encoding="utf-8",
    )
    set_extra_skill_roots([root])
    reset_registry()
    reg = get_registry()
    assert "hello-ext" in reg
    assert "experiment" in reg
    infos = {i.name: i for i in list_skills()}
    assert infos["hello-ext"].source.endswith("stub_explore_pkg")
    set_extra_skill_roots([])
    reset_registry()


def test_configure_skill_paths_loads_example_stub():
    repo = Path(__file__).resolve().parents[1]
    stub_parent = repo / "examples"
    configure_skill_paths([stub_parent])
    reg = get_registry()
    assert "stub-explore" in reg
    configure_skill_paths([])
    reset_registry()


def test_plan_start_binds_explicit_skill(tmp_path: Path):
    repo = Path(__file__).resolve().parents[1]
    configure_skill_paths([repo / "examples"])
    store = plan_start(
        tmp_path,
        "用我的 stub-explore skill 监督 examples/toy_project，干跑",
        skills=["stub-explore"],
        project_root=str(repo / "examples" / "toy_project"),
        records_mode="normal",
    )
    plan = store.load_plan()
    assert plan is not None
    assert plan.skills[0].name == "stub-explore"
    assert plan.skills[0].config.get("skill_source")
    configure_skill_paths([])
    reset_registry()


def test_secondary_metrics_from_nl():
    contract = {
        "primary_metric": "eval_return",
        "higher_is_better": True,
        "whitelist": ["lr"],
    }
    metric, higher, secondary, reason = _propose_objective(
        "优化 eval_return、comfort、energy",
        contract,
    )
    assert metric == "eval_return"
    assert higher is True
    names = [s["name"] for s in secondary]
    assert "comfort" in names or "energy" in names
    assert "primary=" in reason or "named" in reason.lower() or "NL" in reason


def test_draft_config_keeps_secondary(tmp_path: Path):
    examples = tmp_path / "examples" / "demo"
    examples.mkdir(parents=True)
    (examples / "patrol.project.yaml").write_text(
        "patrol_version: 1\nname: demo\nprimary_metric: score\nhigher_is_better: true\n"
        "whitelist: [lr]\n",
        encoding="utf-8",
    )
    skill = ExperimentSkill()
    cfg = skill.draft_config(
        "监督 examples/demo，优化 score、val_acc",
        {"patrol_root": str(tmp_path)},
    )
    obj = cfg["objective"]
    assert obj["primary_metric"] in ("score", "val_acc")
    # When both named, expect secondary list present for the non-primary
    if obj["primary_metric"] == "score":
        secs = obj.get("secondary_metrics") or []
        assert any((s.get("name") if isinstance(s, dict) else s) == "val_acc" for s in secs)


def test_normal_mode_skips_verbose_journal(tmp_path: Path):
    root = tmp_path / "patrol"
    root.mkdir()
    store = plan_start(
        root,
        "监督 examples/toy_project，干跑，提高 score",
        skills=["experiment"],
        project_root=str(Path(__file__).resolve().parents[1] / "examples" / "toy_project"),
        records_mode="normal",
    )
    assert store.records_mode == "normal"
    assert not journal_enabled(store.dir, kind="lifecycle")
    assert journal_enabled(store.dir, kind="trial")
    append_journal(store.dir, kind="think", payload={"summary": "x"})
    # think should not create file if only think attempted — but trial may exist from other paths
    append_journal(store.dir, kind="lifecycle", payload={"type": "x"})
    if journal_path(store.dir).exists():
        text = journal_path(store.dir).read_text(encoding="utf-8")
        assert '"kind": "think"' not in text
        assert '"kind": "lifecycle"' not in text


def test_debug_mode_writes_journal(tmp_path: Path):
    root = tmp_path / "patrol"
    root.mkdir()
    store = plan_start(
        root,
        "监督 examples/toy_project，干跑，提高 score",
        skills=["experiment"],
        project_root=str(Path(__file__).resolve().parents[1] / "examples" / "toy_project"),
        records_mode="debug",
    )
    assert store.is_debug
    assert journal_enabled(store.dir, kind="think")
    append_journal(store.dir, kind="think", payload={"summary": "hello"})
    assert journal_path(store.dir).exists()
    rows = journal_path(store.dir).read_text(encoding="utf-8").strip().splitlines()
    assert any(json.loads(r).get("kind") == "think" for r in rows)


def test_resolve_external_roots_env(monkeypatch, tmp_path: Path):
    d = tmp_path / "cust"
    d.mkdir()
    monkeypatch.setenv("PATROL_SKILL_PATHS", str(d))
    set_extra_skill_roots([])
    roots = resolve_external_skill_roots()
    assert any(p.resolve() == d.resolve() for p in roots)
