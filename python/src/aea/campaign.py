from __future__ import annotations

from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

import yaml


DEFAULT_GTT_WORKSPACE = Path("/home/huangyouhan/projects/GTTworkspace")


@dataclass
class Budgets:
    max_runs: int = 8
    max_llm_calls: int = 20
    max_wall_hours: float = 48.0


@dataclass
class Objective:
    primary_metric: str = "eval_return"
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
    quiet_sec: float = 1800.0
    stall_sec: float = 7200.0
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
    base_url: str = "http://127.0.0.1:8012/v1"
    api_key: str = "sk-a800-unified-local"
    model: str = "gpt-5.4-mini"
    timeout_sec: int = 120


@dataclass
class PatrolConfig:
    """Timer that wakes Pi agent (not a parallel LLM optimizer)."""

    interval_sec: int = 3600
    timeout_sec: int = 900  # max length of one Pi session


@dataclass
class CampaignSpec:
    name: str
    adapter: str = "generic"
    mode: str = "explore"
    tick_sec: int = 3600  # legacy alias; prefer patrol.interval_sec
    gpus: list[int] = field(default_factory=lambda: [0, 1, 2])
    project_root: str | None = None
    gtt_workspace: str = str(DEFAULT_GTT_WORKSPACE)
    budgets: Budgets = field(default_factory=Budgets)
    objective: Objective = field(default_factory=Objective)
    seed_queue: list[LaunchBlock] = field(default_factory=list)
    explore_template: LaunchBlock | None = None
    attach: list[AttachSpec] = field(default_factory=list)
    explore: ExploreConfig = field(default_factory=ExploreConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    patrol: PatrolConfig = field(default_factory=PatrolConfig)
    report_dir: str | None = None
    state_dir: str | None = None

    def resolved_report_dir(self, aea_root: Path | None = None) -> Path:
        """Human/machine reports co-locate with state under records/<name> by default."""
        if self.report_dir:
            return Path(self._expand(self.report_dir))
        if aea_root is not None:
            return Path(aea_root) / "records" / self.name
        if self.project_root:
            return Path(self.project_root) / "reports" / self.name
        return Path(self.gtt_workspace) / "runtime" / "runs" / "shared" / self.name

    def resolved_state_dir(self, aea_root: Path) -> Path:
        if self.state_dir:
            return Path(self._expand(self.state_dir))
        return aea_root / "records" / self.name

    def patrol_interval_sec(self) -> int:
        if self.patrol.interval_sec and self.patrol.interval_sec > 0:
            return int(self.patrol.interval_sec)
        return int(self.tick_sec)
    def _expand(self, value: str) -> str:
        out = (
            value.replace("${GTT_WORKSPACE}", self.gtt_workspace)
            .replace("${name}", self.name)
            .replace("$GTT_WORKSPACE", self.gtt_workspace)
        )
        if self.project_root:
            out = out.replace("${PROJECT_ROOT}", self.project_root).replace(
                "$PROJECT_ROOT", self.project_root
            )
        return out


def _as_dict(obj: Any) -> dict[str, Any]:
    if isinstance(obj, dict):
        return obj
    return {}


def load_campaign(path: Path | str) -> CampaignSpec:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"campaign must be a mapping: {path}")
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
    adapter = str(raw.get("adapter") or ("gtt" if raw.get("gtt_workspace") and not raw.get("project_root") else "generic"))
    if raw.get("project_root") and not raw.get("adapter"):
        adapter = "generic"
    return CampaignSpec(
        name=str(raw["name"]),
        adapter=adapter,
        mode=str(raw.get("mode", "explore")),
        tick_sec=int(raw.get("tick_sec", 3600)),
        gpus=[int(x) for x in (raw.get("gpus") or [0, 1, 2])],
        project_root=str(raw["project_root"]) if raw.get("project_root") else None,
        gtt_workspace=str(raw.get("gtt_workspace", DEFAULT_GTT_WORKSPACE)),
        budgets=budgets,
        objective=objective,
        seed_queue=seed_queue,
        explore_template=explore_template,
        attach=attach,
        explore=explore,
        llm=llm,
        patrol=patrol,
        report_dir=report.get("dir") or raw.get("report_dir"),
        state_dir=raw.get("state_dir"),
    )


def dump_campaign_template(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        """name: example_campaign
adapter: generic
project_root: /path/to/your-experiment-project   # must contain aea.project.yaml
mode: explore
tick_sec: 3600
gpus: [0, 1, 2]
budgets:
  max_runs: 8
  max_llm_calls: 20
  max_wall_hours: 48
objective:
  primary_metric: score
  higher_is_better: true
attach: []
seed_queue:
  - slug: baseline
    variant: v0
    seed: 0
    method: default
    overrides: [lr=0.01]
explore:
  whitelist: [lr, width]
  triggers: [run_finished, stalled, plateau, failed]
  max_new_variants_per_tick: 1
llm:
  base_url: http://127.0.0.1:8012/v1
  api_key: sk-a800-unified-local
  model: gpt-5.4-mini
patrol:
  interval_sec: 3600   # timer wakes Pi agent
  timeout_sec: 900     # skip next slot if previous Pi still running
# reports default under records/<name>
""",
        encoding="utf-8",
    )
