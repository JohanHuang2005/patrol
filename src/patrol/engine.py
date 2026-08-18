from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from patrol.adapters.base import ExperimentAdapter
from patrol.adapters.generic import GenericAdapter
from patrol.campaign import CampaignSpec, LaunchBlock
from patrol.decisions import budget_allows_launch, cancel_queued_from_pi, enqueue_from_pi, maybe_stop
from patrol.explore import record_explore_outcome
from patrol.gpu import (
    gpus_excluded_other_user,
    launch_reserve_mb,
    pick_launch_gpu,
    query_gpus,
    resolve_gpu_allowlist,
)
from patrol.monitor import refresh_all
from patrol.queue import attach_existing, enqueue_launch, mark_launched, pop_next_queued
from patrol.reports import write_tick_artifacts
from patrol.state import CampaignState, RunRecord, StateStore


class Engine:
    """Ops backend for Pi skills: monitor + launch. No built-in LLM explore."""

    def __init__(self, spec: CampaignSpec, project_root: Path) -> None:
        self.spec = spec
        self.project_root = project_root
        self.state_dir = spec.resolved_state_dir(project_root)
        self.report_dir = spec.resolved_report_dir(project_root)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.report_dir.mkdir(parents=True, exist_ok=True)
        self.store = StateStore(self.state_dir / "runtime.json")
        # Journal trials land in report_dir/journal.jsonl via decisions_path.parent
        self.decisions_path = self.report_dir / "journal.jsonl"
        self.chat_log = self.report_dir / "debug" / "llm_chat.log"
        self.adapter = self._make_adapter(spec)

    def _make_adapter(self, spec: CampaignSpec) -> ExperimentAdapter:
        if spec.adapter in ("generic", "", None):
            return GenericAdapter(spec)
        raise ValueError(
            f"unsupported adapter={spec.adapter!r}; only generic is supported "
            "(see docs/CONTRACT.md)"
        )

    def _resolve_run_dir(self, rec: RunRecord) -> str | None:
        resolve = getattr(self.adapter, "resolve_missing_run_dir", None)
        if not callable(resolve):
            return None
        return resolve(tmux_session=rec.tmux_session)

    def load_or_init(self) -> CampaignState:
        from patrol.budgets import ensure_frozen_budgets

        state = self.store.load()
        if state is None:
            state = CampaignState(name=self.spec.name, started_at=time.time())
            ensure_frozen_budgets(state, self.spec)
            for block in self.spec.seed_queue:
                enqueue_launch(state, block)
            for att in self.spec.attach:
                attach_existing(
                    state,
                    run_dir=Path(att.run_dir),
                    label=att.label,
                    gpu=att.gpu,
                )
            self.store.save(state)
            return state
        # Existing campaign: freeze once from current yaml if missing (first upgrade).
        if ensure_frozen_budgets(state, self.spec):
            self.store.save(state)
        return state

    def tick(self, *, dry_launch: bool = False, sync: bool = False) -> Path:
        """Refresh metrics, launch queued runs, write reports. Thinking is Pi's job."""
        state = self.load_or_init()
        state.variants_this_tick = 0
        actions: list[dict[str, Any]] = []
        notes: list[str] = []

        hw = self.spec.hardware
        gpus = query_gpus(hardware=hw)
        excluded = gpus_excluded_other_user(gpus, hardware=hw)
        if excluded:
            notes.append(f"excluded_other_user: {excluded} (other Linux users' compute apps)")
        requested = list(self.spec.gpus or [])
        if requested:
            usable = set(resolve_gpu_allowlist(requested, hardware=hw))
            dropped = [i for i in requested if i not in usable]
            if dropped:
                notes.append(
                    f"plan gpus {requested} but dropped {dropped} due to other-user occupancy "
                    f"(remaining pool: {sorted(usable) or 'none'})"
                )

        triggers = refresh_all(state, self.spec, resolve_run_dir=self._resolve_run_dir)
        for rid, trig in triggers:
            actions.append({"type": "trigger", "run_id": rid, "trigger": trig})
            rec = state.runs.get(rid)
            if rec and rec.status in ("done", "failed", "stalled"):
                if not (rec.next_action or "").startswith("enqueued:"):
                    rec.next_action = "await_pi"
                outcome = record_explore_outcome(state, self.spec, rec)
                if outcome:
                    actions.append({"type": "explore_outcome", "run_id": rid, **outcome})
                    if outcome.get("exhausted"):
                        notes.append(
                            f"direction_exhausted: `{outcome['direction']}` — Pi must change knobs/logic"
                        )

        # Pack by free memory + max_jobs_per_gpu (default 1 = conservative first wave).
        # Same session may co-locate jobs when headroom allows; other-user cards stay excluded.
        planned_jobs: dict[int, int] = {}
        for r in state.runs.values():
            if r.status in ("running", "quiet") and r.gpu is not None:
                planned_jobs[int(r.gpu)] = planned_jobs.get(int(r.gpu), 0) + 1
        planned_mb: dict[int, int] = {}
        reserve = launch_reserve_mb(hw)
        while True:
            ok, reason = budget_allows_launch(state, self.spec)
            if not ok:
                maybe_stop(state, self.spec)
                notes.append(f"launch blocked: {reason}")
                break
            gpu = pick_launch_gpu(
                self.spec.gpus,
                hardware=hw,
                planned_mb=planned_mb,
                planned_jobs=planned_jobs,
                infos=gpus,
            )
            if gpu is None:
                notes.append(
                    "no packable GPU in allowlist (free mem / max_jobs_per_gpu) — "
                    "launch waits; enqueue is still allowed (await_pi)"
                )
                break
            rec = pop_next_queued(state)
            if rec is None:
                break
            block = LaunchBlock.from_dict(rec.launch or {})
            result = self.adapter.launch(block, gpu=gpu, dry_run=dry_launch)
            actions.append(
                {
                    "type": "launch",
                    "run_id": rec.run_id,
                    "gpu": gpu,
                    "ok": result.ok,
                    "dry_run": result.dry_run,
                    "run_dir": result.run_dir,
                    "message": result.message[-300:],
                    "tmux": result.tmux_session,
                }
            )
            if result.ok:
                if not result.run_dir and not result.dry_run:
                    notes.append(f"launch ok but run_dir missing: {rec.run_id}")
                mark_launched(
                    state,
                    rec,
                    gpu=gpu,
                    tmux=result.tmux_session or "",
                    run_dir=result.run_dir,
                )
                planned_jobs[gpu] = planned_jobs.get(gpu, 0) + 1
                planned_mb[gpu] = planned_mb.get(gpu, 0) + reserve
            else:
                rec.status = "failed"
                rec.terminal_reason = f"launch_failed: {result.message[-200:]}"
                rec.next_action = "manual"
                rec.mark_finished()
                break

        if sync:
            msg = self.adapter.sync_registry()
            notes.append(f"sync: {msg[:200]}")
            actions.append({"type": "sync", "ok": True})

        maybe_stop(state, self.spec)
        self.store.save(state)
        write_tick_artifacts(
            spec=self.spec,
            state=state,
            report_dir=self.report_dir,
            tick_actions=actions,
            notes=notes,
            gpus=gpus,
        )
        # Hot state path (status.md is no longer persisted)
        return self.store.path

    def enqueue(
        self,
        *,
        from_run_id: str,
        overrides: list[str],
        hypothesis: str = "",
    ) -> RunRecord | None:
        state = self.load_or_init()
        child = enqueue_from_pi(
            state=state,
            spec=self.spec,
            from_run_id=from_run_id,
            overrides=overrides,
            hypothesis=hypothesis,
            decisions_path=self.decisions_path,
        )
        self.store.save(state)
        return child

    def cancel_queued(self, *, run_id: str, reason: str = "") -> RunRecord | None:
        state = self.load_or_init()
        rec = cancel_queued_from_pi(
            state=state,
            run_id=run_id,
            reason=reason,
            decisions_path=self.decisions_path,
        )
        self.store.save(state)
        return rec
