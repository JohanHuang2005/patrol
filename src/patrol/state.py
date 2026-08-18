from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from patrol.timefmt import format_cst

RunStatus = Literal[
    "queued",
    "running",
    "quiet",
    "stalled",
    "failed",
    "done",
    "skipped",
]


@dataclass
class MetricSnapshot:
    step: int | None
    primary: float | None
    best: float | None
    final: float | None
    updated_at: float
    source: str
    extras: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        # Keep extras small — only last_keys / sampled metrics for reports
        extras = d.get("extras") or {}
        if isinstance(extras, dict) and len(extras) > 8:
            keep = {k: extras[k] for k in list(extras)[:8]}
            d["extras"] = keep
        return d


@dataclass
class RunRecord:
    run_id: str
    status: RunStatus
    label: str
    run_dir: str | None = None
    gpu: int | None = None
    tmux_session: str | None = None
    pid: int | None = None
    launch: dict[str, Any] | None = None
    metric: MetricSnapshot | None = None
    trend: str = "unknown"
    next_action: str = ""
    last_metric_at: float | None = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    started_at_cst: str | None = None
    finished_at_cst: str | None = None
    terminal_reason: str | None = None
    explored_from: str | None = None
    explore_direction: str | None = None
    reference_metric: float | None = None
    explore_outcome_recorded: bool = False

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if self.metric is not None:
            d["metric"] = self.metric.to_dict()
        return d

    def mark_started(self, ts: float | None = None) -> None:
        ts = float(ts if ts is not None else time.time())
        self.started_at = ts
        self.started_at_cst = format_cst(ts)
        self.updated_at = ts

    def mark_finished(self, ts: float | None = None) -> None:
        if self.finished_at is not None:
            return
        ts = float(ts if ts is not None else time.time())
        self.finished_at = ts
        self.finished_at_cst = format_cst(ts)
        self.updated_at = ts


@dataclass
class CampaignState:
    name: str
    started_at: float
    llm_calls: int = 0
    launched_runs: int = 0
    stopped: bool = False
    stopped_reason: str | None = None
    runs: dict[str, RunRecord] = field(default_factory=dict)
    queue_order: list[str] = field(default_factory=list)
    # Human-owned stop limits; frozen at first ops touch. Agent edits to
    # campaigns/*.yaml budgets MUST NOT change enforcement.
    frozen_budgets: dict[str, Any] | None = None
    # direction_key -> {consecutive_failures, trials, ...}
    explore_dirs: dict[str, Any] = field(default_factory=dict)
    # Enqueues since the last Engine.tick reset (enforces max_new_variants_per_tick).
    variants_this_tick: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "started_at": self.started_at,
            "started_at_cst": format_cst(self.started_at),
            "llm_calls": self.llm_calls,
            "launched_runs": self.launched_runs,
            "stopped": self.stopped,
            "stopped_reason": self.stopped_reason,
            "queue_order": list(self.queue_order),
            "frozen_budgets": self.frozen_budgets,
            "explore_dirs": dict(self.explore_dirs or {}),
            "variants_this_tick": int(self.variants_this_tick or 0),
            "runs": {k: v.to_dict() for k, v in self.runs.items()},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CampaignState:
        runs: dict[str, RunRecord] = {}
        for rid, raw in (data.get("runs") or {}).items():
            metric = None
            if raw.get("metric"):
                mraw = dict(raw["metric"])
                # tolerate unknown keys in extras only
                known_m = {"step", "primary", "best", "final", "updated_at", "source", "extras"}
                metric = MetricSnapshot(**{k: v for k, v in mraw.items() if k in known_m})
            runs[rid] = RunRecord(
                run_id=raw["run_id"],
                status=raw["status"],
                label=raw.get("label") or rid,
                run_dir=raw.get("run_dir"),
                gpu=raw.get("gpu"),
                tmux_session=raw.get("tmux_session"),
                pid=raw.get("pid"),
                launch=raw.get("launch"),
                metric=metric,
                trend=raw.get("trend", "unknown"),
                next_action=raw.get("next_action", ""),
                last_metric_at=raw.get("last_metric_at"),
                created_at=float(raw.get("created_at") or time.time()),
                updated_at=float(raw.get("updated_at") or time.time()),
                started_at=_opt_float(raw.get("started_at")),
                finished_at=_opt_float(raw.get("finished_at")),
                started_at_cst=raw.get("started_at_cst"),
                finished_at_cst=raw.get("finished_at_cst"),
                terminal_reason=raw.get("terminal_reason"),
                explored_from=raw.get("explored_from"),
                explore_direction=raw.get("explore_direction"),
                reference_metric=_opt_float(raw.get("reference_metric")),
                explore_outcome_recorded=bool(raw.get("explore_outcome_recorded")),
            )
            # Backfill CST labels for old sessions
            if runs[rid].started_at and not runs[rid].started_at_cst:
                runs[rid].started_at_cst = format_cst(runs[rid].started_at)
            if runs[rid].finished_at and not runs[rid].finished_at_cst:
                runs[rid].finished_at_cst = format_cst(runs[rid].finished_at)
        frozen = data.get("frozen_budgets")
        if frozen is not None and not isinstance(frozen, dict):
            frozen = None
        explore_dirs = data.get("explore_dirs") or {}
        if not isinstance(explore_dirs, dict):
            explore_dirs = {}
        return cls(
            name=data["name"],
            started_at=float(data.get("started_at") or time.time()),
            llm_calls=int(data.get("llm_calls") or 0),
            launched_runs=int(data.get("launched_runs") or 0),
            stopped=bool(data.get("stopped")),
            stopped_reason=data.get("stopped_reason"),
            runs=runs,
            queue_order=list(data.get("queue_order") or []),
            frozen_budgets=frozen,
            explore_dirs=explore_dirs,
            variants_this_tick=int(data.get("variants_this_tick") or 0),
        )


def _opt_float(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class StateStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> CampaignState | None:
        if not self.path.exists():
            return None
        return CampaignState.from_dict(json.loads(self.path.read_text(encoding="utf-8")))

    def save(self, state: CampaignState) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)
