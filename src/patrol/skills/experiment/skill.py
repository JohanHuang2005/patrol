"""Experiment-skill — periodic experiment supervision from an approved plan.

All hardware / explore / sanity / budget defaults are owned by this skill
(see ``defaults.py``). After approve, ops uses the frozen plan config only.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from patrol.session import SessionStore, SkillRef
from patrol.skills.base import (
    CAP_CAMPAIGN,
    CAP_EXPLORE,
    CAP_PROJECT_ROOT,
    SkillInfo,
    ToolSpec,
    TriggerEvent,
)
from patrol.skills.experiment.defaults import (
    DEFAULT_CAMPAIGN_BUDGETS,
    DEFAULT_EXPLORE,
    DEFAULT_PATROL,
    merge_hardware,
    parse_sanity_bounds,
    propose_campaign_budgets,
    sanity_bounds_for_yaml,
)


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
                "explore",
                "调参",
                "监控实验",
                "监督",
                "hyperparam",
                "whitelist",
            ],
            capabilities=[CAP_PROJECT_ROOT, CAP_CAMPAIGN, CAP_EXPLORE],
        )

    def draft_config(self, nl: str, ctx: dict[str, Any]) -> dict[str, Any]:
        """Propose config for the human-readable plan (not silently frozen yet)."""
        patrol_root = Path(str(ctx.get("patrol_root") or "."))
        project_root = ctx.get("project_root") or _guess_project_root(nl, patrol_root)
        root_path = _resolve_project(patrol_root, project_root)
        contract = _load_contract(root_path)

        metric, higher, secondary, metric_reason = _propose_objective(nl, contract)
        project_whitelist = list(contract.get("whitelist") or [])
        whitelist, wl_reason = _propose_whitelist(nl, project_whitelist)
        seed, seed_reason = _propose_seed(nl, contract)
        gpus, gpu_reason = _propose_gpus(nl)
        dry_launch, dry_reason = _propose_dry_launch(nl)
        budgets = propose_campaign_budgets(nl)
        hardware = merge_hardware(_parse_hardware_hints(nl))
        explore = dict(DEFAULT_EXPLORE)
        patrol = dict(DEFAULT_PATROL)
        sanity_bounds = sanity_bounds_for_yaml()
        extra_bounds = parse_sanity_bounds(contract.get("sanity_bounds"))
        for key, (lo, hi) in extra_bounds.items():
            sanity_bounds[key] = [float(lo), float(hi)]

        objective: dict[str, Any] = {
            "primary_metric": metric,
            "higher_is_better": higher,
        }
        if secondary:
            objective["secondary_metrics"] = secondary

        return {
            "project_root": project_root,
            "adapter": "generic",
            "objective": objective,
            "gpus": gpus,
            "whitelist": whitelist,
            "project_whitelist_full": project_whitelist,
            "seed": seed,
            "dry_launch": dry_launch,
            "budgets": budgets,
            "hardware": hardware,
            "explore": explore,
            "patrol": patrol,
            "sanity_bounds": sanity_bounds,
            "proposal_notes": {
                "objective": metric_reason,
                "whitelist": wl_reason,
                "seed": seed_reason,
                "gpus": gpu_reason,
                "dry_launch": dry_reason,
                "hardware": (
                    f"idle_mem_mb={hardware['idle_mem_mb']} "
                    f"idle_util_pct={hardware['idle_util_pct']} "
                    f"idle_min_free_mb={hardware['idle_min_free_mb']} "
                    f"launch_reserve_mb={hardware['launch_reserve_mb']} "
                    f"max_jobs_per_gpu={hardware['max_jobs_per_gpu']} "
                    f"(skill defaults; packing knobs tunable after approve via patrol_update_hardware)"
                ),
                "budgets": (
                    f"max_runs={budgets['max_runs']} max_llm_calls={budgets['max_llm_calls']} "
                    f"max_wall_hours={budgets['max_wall_hours']}"
                ),
                "review_hint": (
                    "请人确认：目标指标、可调参数白名单、初始 seed、hardware/explore 策略。"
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
            errs.append(
                "project_root is required — pass a path that contains patrol.project.yaml "
                "(or mention the project directory name in NL)"
            )
        obj = config.get("objective") or {}
        if not obj.get("primary_metric"):
            errs.append("objective.primary_metric is required")
        if not config.get("whitelist"):
            errs.append("whitelist is empty — propose knobs or point at patrol.project.yaml")
        full = set(config.get("project_whitelist_full") or [])
        if not full and root:
            # Load from project contract at validate time (not persisted in session)
            try:
                patrol_root = Path(".")
                root_path = _resolve_project(patrol_root, str(root))
                if root_path is None and Path(str(root)).exists():
                    root_path = Path(str(root))
                contract = _load_contract(root_path)
                full = set(contract.get("whitelist") or [])
            except Exception:  # noqa: BLE001
                full = set()
        if full:
            bad = [k for k in (config.get("whitelist") or []) if k not in full]
            if bad:
                errs.append(f"whitelist keys not in project contract: {bad}")
        return errs

    def briefing(self, store: SessionStore, ref: SkillRef) -> str:
        from patrol.briefing_digest import format_experiment_briefing_block

        meta = store.load_meta()
        approved = bool(meta and meta.status in ("approved", "running", "stopped"))
        return format_experiment_briefing_block(store, ref, approved=approved)

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec("patrol_run_tick", "Session wakeup / ops tick for this experiment plan."),
            ToolSpec(
                "patrol_enqueue",
                "Enqueue whitelist overrides expected to beat / not worsen baseline or global best. "
                "Read Original brief + explore_history first. "
                "One whitelist key per trial relative to seed/defaults (does not inherit parent overrides). "
                "Queued siblings stay queued. Prefer forking from global_best. "
                "Rejects absurd values and directions with ≥3 consecutive metric regressions "
                "(reason=direction_exhausted — must change knobs/logic). "
                "Honors max_new_variants_per_tick.",
            ),
            ToolSpec(
                "patrol_queue_cancel",
                "Cancel a queued run that conflicts with the Original brief, is duplicate, "
                "or is an already-regressed direction. Does not kill running jobs.",
            ),
            ToolSpec("patrol_report", "Generate session report."),
        ]

    def on_tick(self, store: SessionStore, ref: SkillRef) -> list[dict[str, Any]]:
        actions: list[dict[str, Any]] = []
        cfg = dict(ref.config)
        try:
            from patrol.engine import Engine

            patrol_root = store.root
            spec = build_campaign_spec(store, cfg)
            engine = Engine(spec, patrol_root)
            dry = bool(cfg.get("dry_launch"))
            path = engine.tick(dry_launch=dry, sync=False)
            actions.append({"type": "tick", "report_hint": str(path), "dry_launch": dry})
        except Exception as exc:
            actions.append({"type": "tick_error", "error": str(exc)})
        return actions

    def triggers(self, store: SessionStore, ref: SkillRef) -> list[TriggerEvent]:
        events: list[TriggerEvent] = []
        if not store.runtime_path.exists():
            return events
        try:
            from patrol.state import CampaignState

            raw = json.loads(store.runtime_path.read_text(encoding="utf-8"))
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

    def enrich_notify(
        self, store: SessionStore, ref: SkillRef, payload: dict[str, Any]
    ) -> dict[str, Any]:
        from patrol.skills.experiment.notify_enrich import enrich_experiment_notify

        return enrich_experiment_notify(store, ref, payload)

    def report_section(self, store: SessionStore, ref: SkillRef) -> str:
        cfg = ref.config
        lines = [
            "## Experiment-skill",
            f"- project_root: {cfg.get('project_root')}",
            f"- objective: {json.dumps(cfg.get('objective') or {}, ensure_ascii=False)}",
            f"- whitelist: {cfg.get('whitelist')}",
            f"- gpus: {cfg.get('gpus')}",
            f"- hardware: {json.dumps(cfg.get('hardware') or {}, ensure_ascii=False)}",
        ]
        if store.runtime_path.exists():
            try:
                from patrol.campaign import Objective
                from patrol.run_compare import build_run_comparison, render_comparison_markdown
                from patrol.state import CampaignState

                state = CampaignState.from_dict(json.loads(store.runtime_path.read_text(encoding="utf-8")))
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
        return "\n".join(lines) + "\n"


def _resolve_project(patrol_root: Path, project_root: str | None) -> Path | None:
    if not project_root:
        return None
    p = Path(project_root)
    if not p.is_absolute():
        p = patrol_root / p
    return p if p.exists() else None


def _load_contract(root_path: Path | None) -> dict[str, Any]:
    if root_path is None:
        return {}
    path = root_path / "patrol.project.yaml"
    if not path.exists():
        return {}
    try:
        import yaml

        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return raw if isinstance(raw, dict) else {}
    except (OSError, yaml.YAMLError, TypeError):
        return {}


def _iter_project_roots(patrol_root: Path) -> list[Path]:
    """Find directories that contain patrol.project.yaml (shallow scan)."""
    roots: list[Path] = []
    candidates = [patrol_root / "examples", patrol_root]
    seen: set[Path] = set()
    for base in candidates:
        if not base.is_dir():
            continue
        # Direct children first (examples/<name>/patrol.project.yaml)
        try:
            children = sorted(base.iterdir())
        except OSError:
            continue
        for child in children:
            if not child.is_dir():
                continue
            contract = child / "patrol.project.yaml"
            if contract.is_file():
                resolved = child.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    roots.append(child)
        # Also accept patrol_root itself if it is a project
        if (base / "patrol.project.yaml").is_file():
            resolved = base.resolve()
            if resolved not in seen:
                seen.add(resolved)
                roots.append(base)
    return roots


def _guess_project_root(nl: str, patrol_root: Path) -> str | None:
    """Resolve project_root from NL without hardcoding example names.

    Prefer explicit paths; else match against discovered ``patrol.project.yaml`` dirs.
    """
    # Explicit relative/absolute path containing patrol.project.yaml
    for m in re.finditer(r"((?:\./|../|/)?(?:[\w.\-]+/)+[\w.\-]+)", nl):
        cand = m.group(1).rstrip("/.,;")
        path = Path(cand)
        if not path.is_absolute():
            path = patrol_root / path
        if (path / "patrol.project.yaml").is_file():
            try:
                return str(path.resolve().relative_to(patrol_root.resolve()))
            except ValueError:
                return str(path.resolve())

    # Bare "examples/foo" style
    m = re.search(r"(examples/[\w\-]+)", nl)
    if m:
        rel = m.group(1)
        if (patrol_root / rel / "patrol.project.yaml").is_file():
            return rel

    # Match NL tokens against discovered project directory names / contract names
    projects = _iter_project_roots(patrol_root)
    low = nl.lower()
    hits: list[tuple[int, str]] = []
    for root in projects:
        try:
            rel = str(root.resolve().relative_to(patrol_root.resolve()))
        except ValueError:
            rel = str(root)
        name = root.name.lower()
        contract = _load_contract(root)
        cname = str(contract.get("name") or "").lower()
        score = 0
        if name and name in low:
            score += 3
        if cname and cname in low:
            score += 2
        if rel.lower() in low:
            score += 4
        if score:
            hits.append((score, rel))
    if hits:
        hits.sort(key=lambda x: (-x[0], x[1]))
        return hits[0][1]
    return None


def _propose_objective(
    nl: str, contract: dict[str, Any]
) -> tuple[str, bool, list[dict[str, Any]], str]:
    """Return primary metric, direction, optional secondary_metrics, and reason."""
    text = nl.lower()
    named = _extract_named_metrics(nl, contract)
    secondary: list[dict[str, Any]] = []

    def _hib_for(name: str, default: bool = True) -> bool:
        low = name.lower()
        if any(x in low for x in ("mse", "loss", "error", "mae", "rmse", "能耗", "energy_cost")):
            return False
        if "越低越好" in nl or "minimize" in text or "降低" in nl:
            if name == (named[0] if named else ""):
                return False
        return default

    if named:
        primary = named[0]
        higher = _hib_for(primary, bool(contract.get("higher_is_better", True)))
        if "越低越好" in nl or "minimize" in text:
            higher = False
        if "越高越好" in nl or "maximize" in text or "提高" in nl or "提升" in nl:
            higher = True
        for m in named[1:]:
            secondary.append({"name": m, "higher_is_better": _hib_for(m)})
        reason = f"NL named metrics primary={primary} secondary={[s['name'] for s in secondary]}"
        return primary, higher, secondary, reason

    if contract.get("primary_metric"):
        metric = str(contract["primary_metric"])
        higher = bool(contract.get("higher_is_better", True))
        if "越低越好" in nl or "minimize" in text or "降低" in nl:
            higher = False
        if "越高越好" in nl or "maximize" in text or "提高" in nl or "提升" in nl:
            higher = True
        return metric, higher, [], f"from patrol.project.yaml primary_metric={metric}"
    if "val_mse" in text or ("mse" in text and "val" in text):
        return "val_mse", False, [], "NL mentioned val_mse / mse"
    if "val_acc" in text or "accuracy" in text or "准确率" in text:
        return "val_acc", True, [], "NL mentioned accuracy"
    if "eval_return" in text or "回报" in text:
        return "eval_return", True, [], "NL mentioned eval_return"
    if "越低越好" in nl or "minimize" in text:
        return "score", False, [], "NL said minimize; default metric=score"
    return "score", True, [], "default score (higher better); confirm in plan"


def _extract_named_metrics(nl: str, contract: dict[str, Any]) -> list[str]:
    """Pick metric tokens mentioned after 优化/optimize, or known contract-like names in NL."""
    import re

    known: list[str] = []
    if contract.get("primary_metric"):
        known.append(str(contract["primary_metric"]))
    # Common metric identifiers appearing as bare tokens
    candidates = [
        "eval_return",
        "val_acc",
        "val_mse",
        "score",
        "accuracy",
        "loss",
        "energy",
        "comfort",
        "reward",
    ]
    for c in candidates:
        if c not in known:
            known.append(c)

    found: list[str] = []
    # Explicit list after 优化 / optimize
    m = re.search(
        r"(?:优化|optimize|maximi[sz]e|minimi[sz]e|提高|提升|降低)\s*[:：]?\s*(.+?)(?:[;；。\n]|$)",
        nl,
        flags=re.I,
    )
    blob = m.group(1) if m else nl
    # Split on common separators
    parts = re.split(r"[,，、/\s]+|(?:\s+和\s+)|(?:\s+与\s+)|(?:\s+and\s+)", blob)
    for part in parts:
        token = part.strip().strip("`\"'")
        if not token or len(token) > 64:
            continue
        # Prefer exact known names
        low = token.lower().replace("-", "_")
        for k in known:
            if k.lower() == low or k.lower().replace(".", "_") == low:
                if k not in found:
                    found.append(k)
                break
        else:
            # Snake / dotted identifier that looks like a metric
            if re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]{1,62}", token) and (
                "_" in token or "." in token or token.lower() in known
            ):
                if token not in found:
                    found.append(token)
    # Also scan full NL for known metrics not yet collected
    low_nl = nl.lower()
    for k in known:
        if k.lower() in low_nl and k not in found:
            # Only add if user likely named it (not just contract default scan of whole NL without 优化)
            if any(w in nl for w in ("优化", "optimize", "指标", "metric")) or k.lower() in low_nl.split():
                if f"`{k}`" in nl or k in nl or k.lower() in low_nl:
                    # Avoid auto-adding contract primary unless clearly present as a word
                    if re.search(rf"(?<![A-Za-z0-9_]){re.escape(k)}(?![A-Za-z0-9_])", nl, flags=re.I):
                        found.append(k)
    # Dedupe preserving order
    out: list[str] = []
    for x in found:
        if x not in out:
            out.append(x)
    return out


def _propose_whitelist(nl: str, project_whitelist: list[str]) -> tuple[list[str], str]:
    """Agent proposal: prefer knobs mentioned in NL; else full project whitelist."""
    if not project_whitelist:
        guessed = []
        for key in ("lr", "learning_rate", "batch_size", "epochs", "width", "steps", "dropout", "hidden"):
            if key.replace("_", "") in nl.lower().replace("_", "") or key in nl:
                guessed.append("lr" if key == "learning_rate" else key)
        guessed = list(dict.fromkeys(guessed)) or ["lr"]
        return guessed, "no project whitelist; guessed from NL (please edit)"

    mentioned: list[str] = []
    low = nl.lower()
    for key in project_whitelist:
        if key.lower() in low or key.replace("_", "") in low.replace("_", ""):
            mentioned.append(key)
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
    del contract  # reserved for future contract seed examples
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
    if re.search(r"自动|auto\s*gpu|空闲|全部|any\s*gpu|all\s*gpu", nl, re.I):
        return [], "NL asked auto/all/idle GPUs — empty allowlist means any idle GPU"
    return [], (
        "gpus not pinned — empty allowlist means any idle GPU available to this user "
        "(other users' cards auto-excluded; sessions may share the pool)"
    )


def _parse_hardware_hints(nl: str) -> dict[str, Any]:
    """Optional NL overrides for skill hardware defaults."""
    out: dict[str, Any] = {}
    m = re.search(r"idle_mem(?:_mb)?\s*[:=]?\s*(\d+)", nl, re.I)
    if m:
        out["idle_mem_mb"] = int(m.group(1))
    m = re.search(r"idle_util(?:_pct)?\s*[:=]?\s*(\d+)", nl, re.I)
    if m:
        out["idle_util_pct"] = int(m.group(1))
    m = re.search(r"idle_min_free(?:_mb)?\s*[:=]?\s*(\d+)", nl, re.I)
    if m:
        out["idle_min_free_mb"] = int(m.group(1))
    m = re.search(r"launch_reserve(?:_mb)?\s*[:=]?\s*(\d+)", nl, re.I)
    if m:
        out["launch_reserve_mb"] = int(m.group(1))
    m = re.search(r"max_jobs_per_gpu\s*[:=]?\s*(\d+|null|none)", nl, re.I)
    if m:
        raw = m.group(1).lower()
        out["max_jobs_per_gpu"] = None if raw in ("null", "none") else int(raw)
    m = re.search(r"max_queue_depth\s*[:=]?\s*(\d+)", nl, re.I)
    if m:
        out["max_queue_depth"] = int(m.group(1))
    if re.search(r"allow_other_user\s*[:=]?\s*(1|true|yes|on)", nl, re.I):
        out["allow_other_user"] = True
    return out


def persist_config(store: SessionStore, cfg: dict[str, Any]) -> None:
    """Write executable campaign skill config back onto session draft/spec."""
    from patrol.session import strip_semantic_config
    from patrol.skills import plan_skill_ref
    from patrol.skills.base import CAP_CAMPAIGN

    plan = store.load_plan()
    if not plan:
        return
    ref = plan_skill_ref(plan, CAP_CAMPAIGN)
    if ref is None:
        return
    exec_cfg, _ = strip_semantic_config(cfg)
    # Never persist ephemeral path fields
    exec_cfg.pop("campaign_yaml", None)
    ref.config = exec_cfg
    store.save_plan(plan, snapshot=False)
    meta = store.load_meta()
    if meta and meta.status in ("approved", "running"):
        store.freeze_spec_from_draft()


# Backward-compatible aliases used by session_engine / plan
_persist_exp_config = persist_config


def campaign_payload(store: SessionStore, cfg: dict[str, Any]) -> dict[str, Any]:
    """Build the internal campaign mapping from frozen/executable skill config."""
    project_root = cfg.get("project_root")
    if not project_root:
        raise ValueError("experiment config missing project_root")
    obj = cfg.get("objective") or {}
    seed = cfg.get("seed") or {}
    budgets = cfg.get("budgets") or {}
    explore_cfg = {**DEFAULT_EXPLORE, **(cfg.get("explore") or {})}
    patrol_cfg = {**DEFAULT_PATROL, **(cfg.get("patrol") or {})}
    hardware = merge_hardware(cfg.get("hardware") if isinstance(cfg.get("hardware"), dict) else None)
    sanity = cfg.get("sanity_bounds") or sanity_bounds_for_yaml()
    return {
        "name": f"session_{store.session_id}",
        "adapter": cfg.get("adapter") or "generic",
        "project_root": project_root,
        "mode": "explore",
        "gpus": list(cfg.get("gpus") or []),
        "budgets": {
            "max_runs": int(budgets.get("max_runs", DEFAULT_CAMPAIGN_BUDGETS["max_runs"])),
            "max_llm_calls": int(budgets.get("max_llm_calls", DEFAULT_CAMPAIGN_BUDGETS["max_llm_calls"])),
            "max_wall_hours": float(budgets.get("max_wall_hours", DEFAULT_CAMPAIGN_BUDGETS["max_wall_hours"])),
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
            "max_new_variants_per_tick": int(explore_cfg.get("max_new_variants_per_tick", 2)),
            "quiet_sec": float(explore_cfg.get("quiet_sec", 180)),
            "stall_sec": float(explore_cfg.get("stall_sec", 1800)),
        },
        "patrol": {
            "interval_sec": int(patrol_cfg.get("interval_sec", 300)),
            "timeout_sec": int(patrol_cfg.get("timeout_sec", 600)),
        },
        "hardware": hardware,
        "sanity_bounds": sanity,
        "report": {"dir": str(store.dir)},
        "state_dir": str(store.dir),
    }


def build_campaign_spec(store: SessionStore, cfg: dict[str, Any]):
    """In-memory CampaignSpec from session skill config (no yaml required)."""
    from patrol.campaign import campaign_spec_from_dict

    payload = campaign_payload(store, cfg)
    if store.is_debug:
        import yaml

        path = store.ensure_subdir("debug") / "campaign.from_plan.yaml"
        path.write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8")
    spec = campaign_spec_from_dict(payload)
    patrol_root = store.root
    if spec.project_root and not Path(spec.project_root).is_absolute():
        spec.project_root = str((patrol_root / spec.project_root).resolve())
    spec.report_dir = str(store.dir)
    spec.state_dir = str(store.dir)
    return spec


def materialize_campaign(store: SessionStore, cfg: dict[str, Any]) -> str:
    """Legacy helper: export campaign yaml under debug/ and return its path."""
    import yaml

    payload = campaign_payload(store, cfg)
    path = store.ensure_subdir("debug") / "campaign.from_plan.yaml"
    path.write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return str(path)


# Backward-compatible alias
_ensure_plan_campaign = materialize_campaign
