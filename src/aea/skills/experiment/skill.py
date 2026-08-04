"""Experiment-skill — periodic experiment supervision from an approved plan.

Config (whitelist, objective, seed, gpus) is drafted into the session plan for
human review; after approve, ops uses the frozen plan config only.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from aea.defaults import DEFAULT_CAMPAIGN_BUDGETS, propose_campaign_budgets
from aea.session import SessionStore, SkillRef
from aea.skills.base import SkillInfo, ToolSpec, TriggerEvent


class ExperimentSkill:
    def describe(self) -> SkillInfo:
        return SkillInfo(
            name="experiment",
            title="Experiment supervision",
            description=(
                "Draft experiment plan (objective/whitelist/seed), then monitor runs, "
                "fill idle GPUs, and enqueue whitelist overrides."
            ),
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
                "explore",
                "调参",
                "监控实验",
                "监督",
            ],
        )

    def draft_config(self, nl: str, ctx: dict[str, Any]) -> dict[str, Any]:
        """Propose config for the human-readable plan (not silently frozen yet)."""
        aea_root = Path(str(ctx.get("aea_root") or "."))
        project_root = ctx.get("project_root") or _guess_project_root(nl)
        root_path = _resolve_project(aea_root, project_root)
        contract = _load_contract(root_path)

        metric, higher, metric_reason = _propose_objective(nl, contract)
        project_whitelist = list(contract.get("whitelist") or [])
        whitelist, wl_reason = _propose_whitelist(nl, project_whitelist)
        seed, seed_reason = _propose_seed(nl, contract)
        gpus, gpu_reason = _propose_gpus(nl)
        dry_launch, dry_reason = _propose_dry_launch(nl)
        budgets = propose_campaign_budgets(nl)

        return {
            "project_root": project_root,
            "adapter": "generic",
            "objective": {
                "primary_metric": metric,
                "higher_is_better": higher,
            },
            "gpus": gpus,
            "whitelist": whitelist,
            "project_whitelist_full": project_whitelist,
            "seed": seed,
            "dry_launch": dry_launch,
            "budgets": budgets,
            "proposal_notes": {
                "objective": metric_reason,
                "whitelist": wl_reason,
                "seed": seed_reason,
                "gpus": gpu_reason,
                "dry_launch": dry_reason,
                "budgets": (
                    f"max_runs={budgets['max_runs']} max_llm_calls={budgets['max_llm_calls']} "
                    f"max_wall_hours={budgets['max_wall_hours']}"
                ),
                "review_hint": (
                    "请人确认：目标指标、可调参数白名单、初始 seed。"
                    "gpus 为空表示在「对本用户可用」的空闲卡中交叉选卡（不锁死单卡；他人占用卡自动剔除）；"
                    "若写 gpu N 仅作候选子集，他人占用时仍会剔除。"
                    "批准后按此配置运行；运行中仅允许 whitelist 内 enqueue，且探索需优于 baseline；"
                    "同方向连续失败 ≥3 次须换方向。"
                ),
            },
        }

    def validate_config(self, config: dict[str, Any]) -> list[str]:
        errs: list[str] = []
        root = config.get("project_root")
        if not root:
            errs.append("project_root is required — tell me which examples/<name> to supervise")
        obj = config.get("objective") or {}
        if not obj.get("primary_metric"):
            errs.append("objective.primary_metric is required")
        if not config.get("whitelist"):
            errs.append("whitelist is empty — propose knobs or point at aea.project.yaml")
        full = set(config.get("project_whitelist_full") or [])
        if full:
            bad = [k for k in (config.get("whitelist") or []) if k not in full]
            if bad:
                errs.append(f"whitelist keys not in project contract: {bad}")
        return errs

    def briefing(self, store: SessionStore, ref: SkillRef) -> str:
        from aea.briefing_digest import format_experiment_briefing_block

        meta = store.load_meta()
        approved = bool(meta and meta.status in ("approved", "running", "stopped"))
        return format_experiment_briefing_block(store, ref, approved=approved)

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec("aea_run_tick", "Session wakeup / ops tick for this experiment plan."),
            ToolSpec(
                "aea_enqueue",
                "Enqueue whitelist overrides expected to beat / not worsen baseline or global best. "
                "Read explore_history in the briefing first (prior configs → effects); "
                "prefer forking from global_best. "
                "Rejects absurd values and directions with ≥3 consecutive metric regressions "
                "(reason=direction_exhausted — must change knobs/logic). "
                "Replaces pending queued siblings from the same parent.",
            ),
            ToolSpec("aea_report", "Generate session report."),
        ]

    def on_tick(self, store: SessionStore, ref: SkillRef) -> list[dict[str, Any]]:
        actions: list[dict[str, Any]] = []
        cfg = dict(ref.config)
        campaign_yaml = _ensure_plan_campaign(store, cfg)
        cfg["campaign_yaml"] = campaign_yaml
        _persist_exp_config(store, cfg)
        try:
            from aea.campaign import load_campaign
            from aea.engine import Engine

            aea_root = store.root
            spec = load_campaign(Path(campaign_yaml))
            if spec.project_root and not Path(spec.project_root).is_absolute():
                spec.project_root = str((aea_root / spec.project_root).resolve())
            spec.report_dir = str(store.dir)
            spec.state_dir = str(store.dir)
            engine = Engine(spec, aea_root)
            # Empty gpus => use all detected GPUs at launch time (not dry-run).
            dry = bool(cfg.get("dry_launch"))
            path = engine.tick(dry_launch=dry, sync=False)
            actions.append({"type": "tick", "status_path": str(path), "dry_launch": dry})
        except Exception as exc:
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
        except (json.JSONDecodeError, OSError, KeyError, TypeError, ValueError) as exc:
            events.append(
                TriggerEvent("state_read_error", str(exc)[:200], severity="warning")
            )
        return events

    def report_section(self, store: SessionStore, ref: SkillRef) -> str:
        cfg = ref.config
        lines = [
            "## Experiment-skill",
            f"- project_root: {cfg.get('project_root')}",
            f"- objective: {json.dumps(cfg.get('objective') or {}, ensure_ascii=False)}",
            f"- whitelist: {cfg.get('whitelist')}",
            f"- gpus: {cfg.get('gpus')}",
        ]
        # Multi-run comparison table
        if store.state_path.exists():
            try:
                from aea.campaign import Objective
                from aea.run_compare import build_run_comparison, render_comparison_markdown
                from aea.state import CampaignState

                state = CampaignState.from_dict(json.loads(store.state_path.read_text(encoding="utf-8")))
                obj_cfg = cfg.get("objective") or {}
                objective = Objective(
                    primary_metric=str(obj_cfg.get("primary_metric") or "score"),
                    higher_is_better=bool(obj_cfg.get("higher_is_better", True)),
                )
                compare = build_run_comparison(state, objective=objective)
                lines += ["", render_comparison_markdown(compare)]
                if state.explore_dirs:
                    lines += [
                        "### Explore directions",
                        "```json",
                        json.dumps(state.explore_dirs, ensure_ascii=False, indent=2),
                        "```",
                        "",
                    ]
            except Exception as exc:  # noqa: BLE001
                lines += ["", f"_comparison unavailable: {exc}_", ""]
        status = store.dir / "status.md"
        if status.exists():
            lines += ["", "### Latest status.md", "```", status.read_text(encoding="utf-8")[:4000], "```"]
        return "\n".join(lines) + "\n"


def _resolve_project(aea_root: Path, project_root: str | None) -> Path | None:
    if not project_root:
        return None
    p = Path(project_root)
    if not p.is_absolute():
        p = aea_root / p
    return p if p.exists() else None


def _load_contract(root_path: Path | None) -> dict[str, Any]:
    if root_path is None:
        return {}
    path = root_path / "aea.project.yaml"
    if not path.exists():
        return {}
    try:
        import yaml

        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return raw if isinstance(raw, dict) else {}
    except (OSError, yaml.YAMLError, TypeError):
        return {}


def _guess_project_root(nl: str) -> str | None:
    m = re.search(r"(examples/[\w\-]+)", nl)
    if m:
        return m.group(1)
    for name in ("etth1_forecast", "cifar100_resnet", "pendulum_world_model", "mnist_cnn", "toy_project"):
        if name in nl:
            return f"examples/{name}"
    return None


def _propose_objective(nl: str, contract: dict[str, Any]) -> tuple[str, bool, str]:
    text = nl.lower()
    if contract.get("primary_metric"):
        metric = str(contract["primary_metric"])
        higher = bool(contract.get("higher_is_better", True))
        # NL can override direction
        if "越低越好" in nl or "minimize" in text or "降低" in nl:
            higher = False
        if "越高越好" in nl or "maximize" in text or "提高" in nl or "提升" in nl:
            higher = True
        return metric, higher, f"from aea.project.yaml primary_metric={metric}"
    if "val_mse" in text or ("mse" in text and "val" in text):
        return "val_mse", False, "NL mentioned val_mse / mse"
    if "val_acc" in text or "accuracy" in text or "准确率" in text:
        return "val_acc", True, "NL mentioned accuracy"
    if "eval_return" in text or "回报" in text:
        return "eval_return", True, "NL mentioned eval_return"
    if "越低越好" in nl or "minimize" in text:
        return "score", False, "NL said minimize; default metric=score"
    return "score", True, "default score (higher better); confirm in plan"


def _propose_whitelist(nl: str, project_whitelist: list[str]) -> tuple[list[str], str]:
    """Agent proposal: prefer knobs mentioned in NL; else full project whitelist."""
    if not project_whitelist:
        # invent a minimal safe set from NL tokens
        guessed = []
        for key in ("lr", "learning_rate", "batch_size", "epochs", "width", "steps", "dropout", "hidden"):
            if key.replace("_", "") in nl.lower().replace("_", "") or key in nl:
                guessed.append("lr" if key == "learning_rate" else key)
        guessed = list(dict.fromkeys(guessed)) or ["lr"]
        return guessed, "no project whitelist; guessed from NL (please edit)"

    mentioned: list[str] = []
    low = nl.lower()
    for key in project_whitelist:
        # match key or common Chinese/English hints
        if key.lower() in low or key.replace("_", "") in low.replace("_", ""):
            mentioned.append(key)
    # also map colloquial
    colloquial = {
        "学习率": "lr",
        "批大小": "batch_size",
        "batch": "batch_size",
        "epoch": "epochs",
        "层数": "n_layers",
        "dropout": "dropout",
        "宽度": "width",
        "hidden": "hidden",
    }
    for word, key in colloquial.items():
        if word in nl or word in low:
            if key in project_whitelist and key not in mentioned:
                mentioned.append(key)

    if mentioned:
        return mentioned, f"NL mentioned subset of project whitelist: {mentioned}"
    return list(project_whitelist), (
        f"NL did not name knobs; proposing full project whitelist ({len(project_whitelist)} keys) for human to trim"
    )


def _propose_seed(nl: str, contract: dict[str, Any]) -> tuple[dict[str, Any], str]:
    seed = {
        "slug": "baseline",
        "variant": "default",
        "seed": 0,
        "overrides": [],
    }
    m = re.search(r"seed\s*[:=]?\s*(\d+)", nl.lower())
    if m:
        seed["seed"] = int(m.group(1))
        return seed, f"seed from NL = {seed['seed']}"
    # optional default overrides from contract examples — keep empty for human fill
    return seed, "baseline seed=0 with empty overrides (edit before approve if needed)"


def _propose_dry_launch(nl: str) -> tuple[bool, str]:
    text = nl.lower()
    if re.search(r"dry[_\s-]?launch\s*(true|1|yes|on)", text):
        return True, "NL requested dry_launch=true (no real GPU)"
    if re.search(r"\b(干跑|dry\s*run)\b", nl, re.I):
        return True, "NL requested dry run / 干跑"
    if re.search(r"dry[_\s-]?launch\s*(false|0|no|off)", text):
        return False, "NL explicitly disabled dry_launch"
    return False, "default dry_launch=false (real launch when GPU idle)"


def _propose_gpus(nl: str) -> tuple[list[int], str]:
    m = re.search(r"gpu[s]?\s*[:=]?\s*\[([0-9,\s]+)\]", nl.lower())
    if m:
        gpus = [int(x.strip()) for x in m.group(1).split(",") if x.strip().isdigit()]
        return gpus, f"gpus from NL list: {gpus}"
    nums = re.findall(r"gpu\s*(\d+)", nl.lower())
    if nums:
        gpus = [int(x) for x in nums]
        return gpus, f"gpus from NL: {gpus}"
    # Default / auto / idle: empty allowlist => runtime uses all detected GPUs.
    if re.search(r"自动|auto\s*gpu|空闲|全部|any\s*gpu|all\s*gpu", nl, re.I):
        return [], "NL asked auto/all/idle GPUs — empty allowlist means any idle GPU"
    return [], (
        "gpus not pinned — empty allowlist means any idle GPU available to this user "
        "(other users' cards auto-excluded; sessions may share the pool)"
    )


def _persist_exp_config(store: SessionStore, cfg: dict[str, Any]) -> None:
    plan = store.load_plan()
    if not plan:
        return
    for ref in plan.skills:
        if ref.name == "experiment":
            ref.config = cfg
            break
    store.save_plan(plan, snapshot=False)


def _ensure_plan_campaign(store: SessionStore, cfg: dict[str, Any]) -> str:
    """Materialize an internal campaign yaml from the approved plan config only."""
    import yaml

    project_root = cfg.get("project_root")
    if not project_root:
        raise ValueError("experiment config missing project_root")
    obj = cfg.get("objective") or {}
    seed = cfg.get("seed") or {}
    path = store.dir / "campaign.from_plan.yaml"
    payload = {
        "name": f"session_{store.session_id}",
        "adapter": cfg.get("adapter") or "generic",
        "project_root": project_root,
        "mode": "explore",
        "gpus": list(cfg.get("gpus") or []),
        "budgets": {
            "max_runs": int((cfg.get("budgets") or {}).get("max_runs", DEFAULT_CAMPAIGN_BUDGETS["max_runs"])),
            "max_llm_calls": int(
                (cfg.get("budgets") or {}).get("max_llm_calls", DEFAULT_CAMPAIGN_BUDGETS["max_llm_calls"])
            ),
            "max_wall_hours": float(
                (cfg.get("budgets") or {}).get("max_wall_hours", DEFAULT_CAMPAIGN_BUDGETS["max_wall_hours"])
            ),
        },
        "objective": {
            "primary_metric": obj.get("primary_metric") or "score",
            "higher_is_better": bool(obj.get("higher_is_better", True)),
        },
        "seed_queue": [
            {
                "slug": seed.get("slug") or "baseline",
                "variant": seed.get("variant") or "default",
                "seed": int(seed.get("seed") or 0),
                "method": seed.get("method") or "default",
                "overrides": list(seed.get("overrides") or []),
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
