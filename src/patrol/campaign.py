from __future__ import annotations

from patrol.env import env_get

from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

import yaml


# Campaign dataclass fallbacks only apply when yaml omits fields (legacy).
# Authoritative defaults live in patrol.skills.experiment.defaults.
_FALLBACK_BUDGETS = {"max_runs": 96, "max_llm_calls": 512, "max_wall_hours": 96.0}


@dataclass
class Budgets:
    max_runs: int = int(_FALLBACK_BUDGETS["max_runs"])
    max_llm_calls: int = int(_FALLBACK_BUDGETS["max_llm_calls"])
    max_wall_hours: float = float(_FALLBACK_BUDGETS["max_wall_hours"])


@dataclass
class HardwareConfig:
    """GPU idle / packing / ownership policy — populated from skill config."""

    idle_mem_mb: int = 8000
    idle_util_pct: int = 50
    idle_min_free_mb: int = 4000
    launch_reserve_mb: int = 2048
    # None => no per-GPU job cap (memory headroom only); default 1 = conservative first wave
    max_jobs_per_gpu: int | None = 1
    max_queue_depth: int | None = None
    allow_other_user: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> HardwareConfig:
        if not data:
            return cls()
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        cleaned: dict[str, Any] = {}
        for k, v in data.items():
            if k not in known:
                continue
            if k == "max_jobs_per_gpu" and v is not None:
                try:
                    cleaned[k] = int(v)
                except (TypeError, ValueError):
                    continue
                continue
            cleaned[k] = v
        return cls(**cleaned)


@dataclass
class Objective:
    primary_metric: str = ""
    higher_is_better: bool = True


@dataclass
class LaunchBlock:
    repo: str = ""
    task: str = ""
    dataset: str = ""
    family: str = ""
    slug: str = "run"
    method: str = "default"
    variant: str = "default"
    seed: int = 42
    config_name: str | None = None
    primary_metric: str | None = None
    overrides: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    required_env: dict[str, str] = field(default_factory=dict)
    entrypoint: list[str] | None = None  # if None, adapter builds default

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LaunchBlock:
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class ExploreConfig:
    whitelist: list[str] = field(default_factory=list)
    triggers: list[str] = field(
        default_factory=lambda: ["run_finished", "stalled", "plateau", "failed"]
    )
    max_new_variants_per_tick: int = 1
    # Fallbacks for legacy yaml; skill materialization writes explicit values.
    quiet_sec: float = 180.0
    stall_sec: float = 1800.0
    plateau_window: int = 3
    plateau_rel_delta: float = 0.02


@dataclass
class AttachSpec:
    """Monitor an existing (possibly legacy) run directory."""

    run_dir: str
    label: str | None = None
    gpu: int | None = None


@dataclass
class LLMConfig:
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    timeout_sec: int = 120

    def __post_init__(self) -> None:
        import os

        if not self.base_url:
            self.base_url = env_get("PATROL_LLM_BASE_URL") or os.environ.get(
                "OPENAI_BASE_URL", ""
            )
        if not self.api_key:
            self.api_key = env_get("PATROL_LLM_API_KEY") or os.environ.get(
                "OPENAI_API_KEY", ""
            )
        if not self.model:
            self.model = env_get("PATROL_LLM_MODEL") or os.environ.get("PI_MODEL", "")


@dataclass
class PatrolConfig:
    """Timer that wakes Pi agent (not a parallel LLM optimizer)."""

    interval_sec: int = 300
    timeout_sec: int = 600  # max length of one Pi session


@dataclass
class CampaignSpec:
    name: str
    adapter: str = "generic"
    mode: str = "explore"
    tick_sec: int = 3600  # legacy alias; prefer patrol.interval_sec
    gpus: list[int] = field(default_factory=list)
    project_root: str | None = None
    budgets: Budgets = field(default_factory=Budgets)
    objective: Objective = field(default_factory=Objective)
    seed_queue: list[LaunchBlock] = field(default_factory=list)
    explore_template: LaunchBlock | None = None
    attach: list[AttachSpec] = field(default_factory=list)
    explore: ExploreConfig = field(default_factory=ExploreConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    patrol: PatrolConfig = field(default_factory=PatrolConfig)
    hardware: HardwareConfig = field(default_factory=HardwareConfig)
    sanity_bounds: dict[str, tuple[float, float]] = field(default_factory=dict)
    report_dir: str | None = None
    state_dir: str | None = None

    def resolved_report_dir(self, patrol_root: Path | None = None) -> Path:
        """Human/machine reports co-locate with state under records/<name> by default."""
        if self.report_dir:
            return Path(self._expand(self.report_dir))
        if patrol_root is not None:
            return Path(patrol_root) / "records" / self.name
        if self.project_root:
            return Path(self.project_root) / "reports" / self.name
        return Path("records") / self.name

    def resolved_state_dir(self, patrol_root: Path) -> Path:
        if self.state_dir:
            return Path(self._expand(self.state_dir))
        return patrol_root / "records" / self.name

    def patrol_interval_sec(self) -> int:
        if self.patrol.interval_sec and self.patrol.interval_sec > 0:
            return int(self.patrol.interval_sec)
        return int(self.tick_sec)

    def _expand(self, value: str) -> str:
        out = value.replace("${name}", self.name)
        if self.project_root:
            out = out.replace("${PROJECT_ROOT}", self.project_root).replace(
                "$PROJECT_ROOT", self.project_root
            )
        return out


def _as_dict(obj: Any) -> dict[str, Any]:
    if isinstance(obj, dict):
        return obj
    return {}


def campaign_spec_from_dict(raw: dict[str, Any]) -> CampaignSpec:
    if not isinstance(raw, dict):
        raise ValueError("campaign must be a mapping")
    if not raw.get("name"):
        raise ValueError("campaign.name is required")

    budgets = Budgets(**{k: v for k, v in _as_dict(raw.get("budgets")).items() if k in Budgets.__dataclass_fields__})
    objective = Objective(
        **{k: v for k, v in _as_dict(raw.get("objective")).items() if k in Objective.__dataclass_fields__}
    )
    explore = ExploreConfig(
        **{k: v for k, v in _as_dict(raw.get("explore")).items() if k in ExploreConfig.__dataclass_fields__}
    )
    llm = LLMConfig(**{k: v for k, v in _as_dict(raw.get("llm")).items() if k in LLMConfig.__dataclass_fields__})
    # Accept legacy `think:` block as patrol timeout only
    raw_patrol = _as_dict(raw.get("patrol"))
    legacy_think = _as_dict(raw.get("think"))
    if legacy_think and "timeout_sec" in legacy_think and "timeout_sec" not in raw_patrol:
        raw_patrol = {**raw_patrol, "timeout_sec": legacy_think["timeout_sec"]}
    if "interval_sec" not in raw_patrol and raw.get("tick_sec") is not None:
        raw_patrol = {**raw_patrol, "interval_sec": int(raw["tick_sec"])}
    patrol = PatrolConfig(
        **{k: v for k, v in raw_patrol.items() if k in PatrolConfig.__dataclass_fields__}
    )

    seed_queue = [LaunchBlock.from_dict(x) for x in (raw.get("seed_queue") or [])]
    explore_template = None
    if raw.get("explore_template"):
        explore_template = LaunchBlock.from_dict(raw["explore_template"])
    attach = []
    for item in raw.get("attach") or []:
        attach.append(
            AttachSpec(
                run_dir=str(item["run_dir"]),
                label=item.get("label"),
                gpu=item.get("gpu"),
            )
        )

    report = _as_dict(raw.get("report"))
    adapter = str(raw.get("adapter") or "generic")
    if adapter not in ("generic", "", None):
        raise ValueError(
            f"unsupported adapter={adapter!r}; only generic is supported "
            "(see docs/CONTRACT.md appendix for removed GTT adapter)"
        )
    hardware = HardwareConfig.from_dict(_as_dict(raw.get("hardware")))
    sanity_bounds = _parse_sanity_bounds(raw.get("sanity_bounds"))
    return CampaignSpec(
        name=str(raw["name"]),
        adapter="generic",
        mode=str(raw.get("mode", "explore")),
        tick_sec=int(raw.get("tick_sec", 3600)),
        gpus=[int(x) for x in (raw.get("gpus") or [])],
        project_root=str(raw["project_root"]) if raw.get("project_root") else None,
        budgets=budgets,
        objective=objective,
        seed_queue=seed_queue,
        explore_template=explore_template,
        attach=attach,
        explore=explore,
        llm=llm,
        patrol=patrol,
        hardware=hardware,
        sanity_bounds=sanity_bounds,
        report_dir=report.get("dir") or raw.get("report_dir"),
        state_dir=raw.get("state_dir"),
    )


def load_campaign(path: Path | str) -> CampaignSpec:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return campaign_spec_from_dict(raw)


def _parse_sanity_bounds(raw: Any) -> dict[str, tuple[float, float]]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, tuple[float, float]] = {}
    for key, val in raw.items():
        if isinstance(val, (list, tuple)) and len(val) == 2:
            try:
                out[str(key)] = (float(val[0]), float(val[1]))
            except (TypeError, ValueError):
                continue
    return out
