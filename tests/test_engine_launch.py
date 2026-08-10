"""Integration tests for Engine.tick dry launch."""

from __future__ import annotations

from pathlib import Path

import yaml

from patrol.engine import Engine


def _write_toy_project(root: Path) -> Path:
    proj = root / "examples" / "toy_project"
    proj.mkdir(parents=True)
    (proj / "scripts").mkdir(parents=True)
    (proj / "scripts" / "run_experiment.py").write_text(
        "#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n",
        encoding="utf-8",
    )
    (proj / "patrol.project.yaml").write_text(
        yaml.safe_dump(
            {
                "patrol_version": 1,
                "name": "toy",
                "primary_metric": "score",
                "higher_is_better": True,
                "whitelist": ["lr", "width"],
                "launch": {
                    "command": [
                        "python3",
                        "scripts/run_experiment.py",
                        "--out",
                        "{run_dir}",
                        "--overrides",
                        "{overrides_file}",
                    ]
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return proj


def _campaign_yaml(tmp_path: Path, proj: Path, records_dir: Path) -> Path:
    path = records_dir / "campaign.from_plan.yaml"
    records_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(
            {
                "name": "test_session",
                "adapter": "generic",
                "project_root": str(proj),
                "mode": "explore",
                "gpus": [],
                "budgets": {"max_runs": 4, "max_llm_calls": 8, "max_wall_hours": 24},
                "objective": {"primary_metric": "score", "higher_is_better": True},
                "seed_queue": [
                    {
                        "slug": "baseline",
                        "variant": "default",
                        "seed": 0,
                        "overrides": [],
                    }
                ],
                "explore": {"whitelist": ["lr", "width"]},
                "report": {"dir": str(records_dir)},
                "state_dir": str(records_dir),
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return path


def test_engine_tick_dry_launch(tmp_path: Path, monkeypatch):
    patrol_root = tmp_path / "patrol"
    patrol_root.mkdir()
    proj = _write_toy_project(patrol_root)
    records = patrol_root / "records" / "sess1"
    cy = _campaign_yaml(patrol_root, proj, records)

    from patrol.campaign import load_campaign

    monkeypatch.setattr("patrol.engine.pick_launch_gpu", lambda *a, **k: 0)

    spec = load_campaign(cy)
    engine = Engine(spec, patrol_root)
    status_path = engine.tick(dry_launch=True)
    assert status_path.exists()

    state = engine.store.load()
    assert state is not None
    assert state.launched_runs == 1
    run = next(r for r in state.runs.values() if r.status == "running" or r.run_dir)
    assert run.run_dir is not None
    run_dir = Path(run.run_dir)
    assert (run_dir / "metrics.jsonl").exists()
    assert (run_dir / "run_manifest.json").exists()


def test_load_campaign_rejects_non_generic(tmp_path: Path):
    path = tmp_path / "bad.yaml"
    path.write_text("name: x\nadapter: gtt\n", encoding="utf-8")
    from patrol.campaign import load_campaign
    import pytest

    with pytest.raises(ValueError, match="unsupported adapter"):
        load_campaign(path)
