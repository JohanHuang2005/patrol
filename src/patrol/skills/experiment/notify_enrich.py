"""Experiment-skill mentor notify enrichment (goal / metric / best run)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from patrol.session import SessionStore, SkillRef
from patrol.state import CampaignState, RunRecord, StateStore


def _clip(text: str, limit: int = 180) -> str:
    t = " ".join(str(text or "").split())
    if len(t) <= limit:
        return t
    return t[: max(0, limit - 1)] + "…"


def _short_goal(goal: str, limit: int = 120) -> str:
    g = " ".join(str(goal or "").split())
    lower = g.lower()
    for needle in ("。launch ", ". launch ", "；launch ", "; launch "):
        j = lower.find(needle)
        if j > 0:
            g = g[:j]
            break
    chunks: list[str] = []
    buf = ""
    for ch in g:
        buf += ch
        if ch in "。.!？?":
            chunks.append(buf.strip())
            buf = ""
            if len(chunks) >= 2:
                break
    if not chunks:
        chunks = [g]
    elif buf.strip() and len(chunks) < 2:
        chunks.append(buf.strip())
    return _clip("".join(chunks), limit)


def experiment_context(store: SessionStore, ref: SkillRef) -> dict[str, Any]:
    doc = store._load_session_doc() or {}
    intent = doc.get("intent") if isinstance(doc.get("intent"), dict) else {}
    goal = intent.get("goal") or doc.get("goal") or ""
    cfg = dict(ref.config or {})
    obj = cfg.get("objective") if isinstance(cfg.get("objective"), dict) else {}
    primary = obj.get("primary_metric") or None
    hib = obj.get("higher_is_better")
    if hib is None and primary:
        hib = True
    project_root = cfg.get("project_root")
    project = Path(str(project_root)).name if project_root else None
    dry = bool(cfg.get("dry_launch")) if "dry_launch" in cfg else None
    return {
        "goal": _short_goal(str(goal)) if goal else None,
        "skill": ref.name,
        "project": project,
        "project_root": str(project_root) if project_root else None,
        "primary_metric": str(primary) if primary else None,
        "higher_is_better": bool(hib) if hib is not None else None,
        "dry_launch": dry,
    }


def best_run_summary(
    state: CampaignState | None,
    *,
    primary_metric: str | None = None,
    higher_is_better: bool | None = True,
) -> dict[str, Any] | None:
    if state is None or not state.runs:
        return None
    hib = True if higher_is_better is None else bool(higher_is_better)
    best_rec: RunRecord | None = None
    best_val: float | None = None
    for rec in state.runs.values():
        if rec.status not in ("done", "quiet", "running", "stalled"):
            continue
        if not rec.metric or rec.metric.best is None:
            continue
        val = float(rec.metric.best)
        if best_val is None:
            best_rec, best_val = rec, val
            continue
        if hib and val > best_val:
            best_rec, best_val = rec, val
        elif not hib and val < best_val:
            best_rec, best_val = rec, val
    if best_rec is None or best_val is None:
        return None
    overrides: list[str] = []
    if isinstance(best_rec.launch, dict):
        raw = best_rec.launch.get("overrides") or []
        if isinstance(raw, list):
            overrides = [str(x) for x in raw[:6]]
    metric_name = primary_metric or "metric"
    return {
        "run_id": best_rec.run_id,
        "label": best_rec.label,
        "status": best_rec.status,
        "metric": metric_name,
        "best": best_val,
        "final": float(best_rec.metric.final) if best_rec.metric and best_rec.metric.final is not None else None,
        "overrides": overrides,
        "display": (
            f"{metric_name}={best_val:.4g}"
            + (f" ({', '.join(overrides)})" if overrides else " (baseline)")
        ),
    }


def enrich_experiment_notify(
    store: SessionStore,
    ref: SkillRef,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Return experiment-only notify fields for Teams / summary."""
    st = StateStore(store.runtime_path).load()
    ctx = experiment_context(store, ref)
    best = best_run_summary(
        st,
        primary_metric=ctx.get("primary_metric"),
        higher_is_better=ctx.get("higher_is_better"),
    )
    bits: list[str] = []
    if ctx.get("project"):
        bits.append(str(ctx["project"]))
    if ctx.get("goal"):
        bits.append(str(ctx["goal"]))
    elif ctx.get("primary_metric"):
        direction = "↑" if ctx.get("higher_is_better", True) else "↓"
        bits.append(f"optimize {ctx['primary_metric']} {direction}")
    if ctx.get("dry_launch"):
        bits.append("dry-run")
    if best and best.get("display"):
        bits.append(f"best {best['display']}")

    facts: list[dict[str, str]] = []
    project = ctx.get("project")
    if project or ref.name:
        label = " / ".join(x for x in (str(project) if project else None, ref.name) if x)
        facts.append({"name": "Experiment", "value": label})
    if ctx.get("goal"):
        facts.append({"name": "Goal", "value": str(ctx["goal"])})
    metric = ctx.get("primary_metric")
    if metric:
        direction = "higher better" if ctx.get("higher_is_better", True) else "lower better"
        dry = " · dry-run" if ctx.get("dry_launch") else ""
        facts.append({"name": "Metric", "value": f"{metric} ({direction}){dry}"})
    if best and best.get("display"):
        facts.append({"name": "Best", "value": str(best["display"])})

    return {
        "facts": facts,
        "summary_bits": bits,
        "experiment": ctx,
        "best_run": best,
    }
