"""Experiment-skill — condensed AEA experiment monitor/launch ops."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from aea.session import SessionStore, SkillRef
from aea.skills.base import SkillInfo, ToolSpec, TriggerEvent


class ExperimentSkill:
    def describe(self) -> SkillInfo:
        return SkillInfo(
            name="experiment",
            title="Experiment supervision",
            description="Monitor training runs, fill idle GPUs, enqueue whitelist overrides.",
            keywords=[
                "实验",
                "训练",
                "gpu",
                "metric",
                "val_",
                "acc",
                "mse",
                "cifar",
                "mnist",
                "etth",
                "pendulum",
                "resnet",
                "patchtst",
                "campaign",
                "explore",
                "调参",
                "监控实验",
            ],
        )

    def draft_config(self, nl: str, ctx: dict[str, Any]) -> dict[str, Any]:
        project_root = ctx.get("project_root") or _guess_project_root(nl)
        metric, higher = _guess_objective(nl)
        gpus = _guess_gpus(nl)
        cfg: dict[str, Any] = {
            "project_root": project_root,
            "adapter": "generic",
            "objective": {
                "primary_metric": metric,
                "higher_is_better": higher,
            },
            "gpus": gpus,
            "whitelist": [],
            "seed": {
                "slug": "baseline",
                "variant": "default",
                "seed": 0,
                "overrides": [],
            },
            "campaign_yaml": None,
        }
        if project_root:
            root_path = Path(str(project_root))
            # resolve relative to aea root if provided
            aea_root = ctx.get("aea_root")
            if aea_root and not root_path.is_absolute():
                root_path = Path(aea_root) / root_path
            contract = root_path / "aea.project.yaml"
            if contract.exists():
                try:
                    import yaml

                    raw = yaml.safe_load(contract.read_text(encoding="utf-8")) or {}
                    cfg["objective"]["primary_metric"] = str(
                        raw.get("primary_metric") or metric
                    )
                    cfg["objective"]["higher_is_better"] = bool(
                        raw.get("higher_is_better", higher)
                    )
                    cfg["whitelist"] = [str(x) for x in (raw.get("whitelist") or [])]
                    if not cfg["project_root"]:
                        cfg["project_root"] = str(root_path)
                except Exception:
                    pass
        return cfg

    def validate_config(self, config: dict[str, Any]) -> list[str]:
        errs: list[str] = []
        root = config.get("project_root")
        if not root:
            errs.append("project_root is required")
        elif not Path(str(root)).exists():
            errs.append(f"project_root not found: {root}")
        obj = config.get("objective") or {}
        if not obj.get("primary_metric"):
            errs.append("objective.primary_metric is required")
        return errs

    def briefing(self, store: SessionStore, ref: SkillRef) -> str:
        cfg = ref.config
        lines = [
            "### Experiment-skill",
            f"- project_root: `{cfg.get('project_root')}`",
            f"- objective: `{json.dumps(cfg.get('objective') or {}, ensure_ascii=False)}`",
            f"- gpus: `{cfg.get('gpus')}`",
            f"- whitelist: `{cfg.get('whitelist')}`",
            "- Use tools: aea_tick / aea_enqueue / aea_status / aea_gpu (config-only explore).",
            "- Do not kill mid-run training; enqueue a new run for new attempts.",
        ]
        status = store.dir / "status.md"
        if status.exists():
            head = "\n".join(status.read_text(encoding="utf-8").splitlines()[:30])
            lines += ["", "#### status.md (head)", "```", head, "```"]
        return "\n".join(lines)

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec("aea_tick", "Refresh experiment ops (monitor + launch queued)."),
            ToolSpec("aea_status", "Show experiment session status."),
            ToolSpec("aea_enqueue", "Enqueue whitelist overrides from a parent run."),
            ToolSpec("aea_gpu", "Show GPU idle snapshot."),
        ]

    def on_tick(self, store: SessionStore, ref: SkillRef) -> list[dict[str, Any]]:
        actions: list[dict[str, Any]] = []
        cfg = dict(ref.config)
        campaign_yaml = cfg.get("campaign_yaml")
        if not campaign_yaml:
            campaign_yaml = _ensure_session_campaign(store, cfg)
            if campaign_yaml:
                cfg["campaign_yaml"] = campaign_yaml
                _persist_exp_config(store, cfg)
        if not campaign_yaml:
            actions.append({"type": "skip", "reason": "no campaign_yaml; plan-only mode"})
            return actions
        try:
            from aea.campaign import load_campaign
            from aea.engine import Engine

            aea_root = store.root
            spec = load_campaign(Path(str(campaign_yaml)))
            if spec.project_root and not Path(spec.project_root).is_absolute():
                spec.project_root = str((aea_root / spec.project_root).resolve())
            spec.report_dir = str(store.dir)
            spec.state_dir = str(store.dir)
            engine = Engine(spec, aea_root)
            dry = bool(cfg.get("dry_launch"))
            if not (cfg.get("gpus") or []):
                dry = True
            path = engine.tick(dry_launch=dry, sync=False)
            actions.append({"type": "tick", "status_path": str(path), "dry_launch": dry})
        except Exception as exc:  # noqa: BLE001
            actions.append({"type": "tick_error", "error": str(exc)})
        return actions

    def triggers(self, store: SessionStore, ref: SkillRef) -> list[TriggerEvent]:
        events: list[TriggerEvent] = []
        if not store.state_path.exists():
            return events
        try:
            from aea.state import CampaignState

            raw = json.loads(store.state_path.read_text(encoding="utf-8"))
            state = CampaignState.from_dict(raw)
            for rec in state.runs.values():
                if rec.status == "done":
                    events.append(TriggerEvent("run_finished", rec.run_id))
                elif rec.status == "failed":
                    events.append(TriggerEvent("failed", rec.run_id, severity="warning"))
                elif rec.status == "stalled":
                    events.append(TriggerEvent("stalled", rec.run_id, severity="critical"))
        except Exception:
            pass
        return events

    def report_section(self, store: SessionStore, ref: SkillRef) -> str:
        cfg = ref.config
        lines = [
            "## Experiment-skill",
            f"- project_root: {cfg.get('project_root')}",
            f"- objective: {json.dumps(cfg.get('objective') or {}, ensure_ascii=False)}",
        ]
        status = store.dir / "status.md"
        if status.exists():
            lines += ["", "### Latest status.md", "```", status.read_text(encoding="utf-8")[:4000], "```"]
        return "\n".join(lines) + "\n"


def _guess_project_root(nl: str) -> str | None:
    m = re.search(r"(examples/[\w\-]+)", nl)
    if m:
        return m.group(1)
    for name in ("etth1_forecast", "cifar100_resnet", "pendulum_world_model", "mnist_cnn", "toy_project"):
        if name in nl:
            return f"examples/{name}"
    return None


def _guess_objective(nl: str) -> tuple[str, bool]:
    text = nl.lower()
    if "val_mse" in text or ("mse" in text and "val" in text):
        return "val_mse", False
    if "val_acc" in text or "accuracy" in text or "准确率" in text:
        return "val_acc", True
    if "eval_return" in text or "回报" in text:
        return "eval_return", True
    if "越低越好" in nl or "minimize" in text:
        return "score", False
    return "score", True


def _guess_gpus(nl: str) -> list[int]:
    m = re.search(r"gpu[s]?\s*[:=]?\s*\[([0-9,\s]+)\]", nl.lower())
    if m:
        return [int(x.strip()) for x in m.group(1).split(",") if x.strip().isdigit()]
    nums = re.findall(r"gpu\s*(\d+)", nl.lower())
    if nums:
        return [int(x) for x in nums]
    return []


def _persist_exp_config(store: SessionStore, cfg: dict[str, Any]) -> None:
    plan = store.load_plan()
    if not plan:
        return
    for ref in plan.skills:
        if ref.name == "experiment":
            ref.config = cfg
            break
    store.save_plan(plan, snapshot=False)


def _ensure_session_campaign(store: SessionStore, cfg: dict[str, Any]) -> str | None:
    """Write a minimal campaign yaml into the session so Engine can tick."""
    import yaml

    project_root = cfg.get("project_root")
    if not project_root:
        return None
    obj = cfg.get("objective") or {}
    name = f"session_{store.session_id}"
    path = store.dir / "campaign.generated.yaml"
    payload = {
        "name": name,
        "adapter": cfg.get("adapter") or "generic",
        "project_root": project_root,
        "mode": "explore",
        "gpus": cfg.get("gpus") or [],
        "budgets": {"max_runs": 8, "max_llm_calls": 20, "max_wall_hours": 48},
        "objective": {
            "primary_metric": obj.get("primary_metric") or "score",
            "higher_is_better": bool(obj.get("higher_is_better", True)),
        },
        "seed_queue": [
            {
                "slug": (cfg.get("seed") or {}).get("slug") or "baseline",
                "variant": (cfg.get("seed") or {}).get("variant") or "default",
                "seed": int((cfg.get("seed") or {}).get("seed") or 0),
                "method": "default",
                "overrides": list((cfg.get("seed") or {}).get("overrides") or []),
            }
        ],
        "explore": {
            "whitelist": list(cfg.get("whitelist") or []),
            "max_new_variants_per_tick": 2,
            "quiet_sec": 180,
            "stall_sec": 1800,
        },
        "patrol": {"interval_sec": 300, "timeout_sec": 600},
        "report": {"dir": str(store.dir)},
        "state_dir": str(store.dir),
    }
    path.write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return str(path)
