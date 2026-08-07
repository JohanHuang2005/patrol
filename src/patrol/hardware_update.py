"""Runtime updates to experiment packing hardware (post-approve, unlocked knobs only)."""

from __future__ import annotations

from typing import Any

from patrol.changes import record_change
from patrol.session import SessionStore
from patrol.skills.experiment.defaults import merge_hardware
from patrol.skills.experiment.skill import persist_config
from patrol.transcript import append_event

# Packing / idle knobs patrol may tune without touching human-reviewed contract.
UPDATABLE_HARDWARE_KEYS = frozenset(
    {
        "idle_mem_mb",
        "idle_util_pct",
        "idle_min_free_mb",
        "launch_reserve_mb",
        "max_jobs_per_gpu",
        "max_queue_depth",
        "allow_other_user",
    }
)


def update_hardware(store: SessionStore, updates: dict[str, Any]) -> dict[str, Any]:
    """Merge packing hardware into frozen experiment skill config.

    Only ``UPDATABLE_HARDWARE_KEYS`` are accepted. Human-reviewed fields
    (whitelist / objective / gpus / seed / project_root) are never touched.
    """
    if not updates:
        raise ValueError("no hardware updates provided")

    unknown = sorted(k for k in updates if k not in UPDATABLE_HARDWARE_KEYS)
    if unknown:
        raise ValueError(f"hardware keys not updatable: {unknown}")

    plan = store.load_plan()
    if plan is None:
        raise RuntimeError("no plan")
    meta = store.load_meta()
    status = str(meta.status) if meta else "drafting"
    if status not in ("approved", "running", "stopped", "completed", "drafting"):
        raise RuntimeError(f"cannot update hardware in status={status}")

    from patrol.skills import plan_skill_ref
    from patrol.skills.base import CAP_CAMPAIGN

    ref = plan_skill_ref(plan, CAP_CAMPAIGN)
    if ref is None:
        raise RuntimeError("no experiment/campaign skill on plan")

    prev_hw = dict(ref.config.get("hardware") or {})
    cleaned: dict[str, Any] = {}
    for k, v in updates.items():
        if k == "max_jobs_per_gpu":
            if v is None or (isinstance(v, str) and v.strip().lower() in ("null", "none", "")):
                cleaned[k] = None
            else:
                cleaned[k] = int(v)
        elif k == "allow_other_user":
            if isinstance(v, str):
                cleaned[k] = v.strip().lower() in ("1", "true", "yes", "on")
            else:
                cleaned[k] = bool(v)
        elif k == "max_queue_depth":
            cleaned[k] = None if v is None else int(v)
        else:
            cleaned[k] = int(v)

    merged = merge_hardware({**prev_hw, **cleaned})
    # Preserve explicit null max_jobs_per_gpu from cleaned
    if "max_jobs_per_gpu" in cleaned:
        merged["max_jobs_per_gpu"] = cleaned["max_jobs_per_gpu"]
    ref.config["hardware"] = merged
    persist_config(store, dict(ref.config))
    store.freeze_spec_from_draft()

    append_event(
        store,
        role="system",
        content=f"hardware_update {cleaned}",
        event_type="hardware_update",
    )
    record_change(
        store,
        kind="hardware_update",
        summary=f"Updated hardware packing knobs: {sorted(cleaned)}",
        payload={"before": prev_hw, "updates": cleaned, "after": merged},
    )
    return {"ok": True, "status": status, "updates": cleaned, "hardware": merged}
