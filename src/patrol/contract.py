from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class LaunchTemplate:
    command: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    workdir: str | None = None


@dataclass
class ProjectContract:
    """Parsed patrol.project.yaml — format any experiment repo can satisfy."""

    path: Path
    patrol_version: int
    name: str
    runs_root: Path
    primary_metric: str = "score"
    higher_is_better: bool = True
    whitelist: list[str] = field(default_factory=list)
    launch: LaunchTemplate = field(default_factory=LaunchTemplate)
    done_markers: list[str] = field(default_factory=lambda: ["EXIT_CODE=0"])
    fail_markers: list[str] = field(
        default_factory=lambda: ["Traceback (most recent call last)", "CUDA out of memory"]
    )
    report_root: Path | None = None

    @property
    def root(self) -> Path:
        return self.path.parent


def load_project_contract(project_root: Path | str) -> ProjectContract:
    root = Path(project_root).expanduser().resolve()
    path = root / "patrol.project.yaml"
    if not path.exists():
        legacy = root / "aea.project.yaml"
        if legacy.exists():
            path = legacy
        else:
            raise FileNotFoundError(
                f"missing {root / 'patrol.project.yaml'}; "
                "project must provide patrol.project.yaml "
                "(legacy aea.project.yaml also accepted; see docs/CONTRACT.md)"
            )
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"invalid project file: {path}")
    version = int(raw.get("patrol_version") or raw.get("aea_version") or 1)
    if version != 1:
        raise ValueError(f"unsupported patrol_version={version} in {path}")
    name = str(raw.get("name") or root.name)
    runs_root = root / str(raw.get("runs_root") or "runs")
    report_root = None
    if raw.get("report_root"):
        report_root = root / str(raw["report_root"])
    launch_raw = raw.get("launch") or {}
    if not isinstance(launch_raw, dict):
        raise ValueError("launch must be a mapping")
    command = launch_raw.get("command") or []
    if not isinstance(command, list) or not command:
        raise ValueError("launch.command must be a non-empty list")
    return ProjectContract(
        path=path,
        patrol_version=version,
        name=name,
        runs_root=runs_root,
        primary_metric=str(raw.get("primary_metric") or "score"),
        higher_is_better=bool(raw.get("higher_is_better", True)),
        whitelist=[str(x) for x in (raw.get("whitelist") or [])],
        launch=LaunchTemplate(
            command=[str(x) for x in command],
            env={str(k): str(v) for k, v in (launch_raw.get("env") or {}).items()},
            workdir=launch_raw.get("workdir"),
        ),
        done_markers=[str(x) for x in (raw.get("done_markers") or ["EXIT_CODE=0"])],
        fail_markers=[
            str(x)
            for x in (
                raw.get("fail_markers")
                or ["Traceback (most recent call last)", "CUDA out of memory"]
            )
        ],
        report_root=report_root,
    )


def render_command(template: list[str], mapping: dict[str, str]) -> list[str]:
    out: list[str] = []
    for part in template:
        rendered = part
        for key, value in mapping.items():
            rendered = rendered.replace("{" + key + "}", value)
        out.append(rendered)
    return out


def validate_campaign_against_project(
    *,
    whitelist: list[str],
    project: ProjectContract,
) -> list[str]:
    """Return list of campaign whitelist keys not allowed by project."""
    if not project.whitelist:
        return []
    allowed = set(project.whitelist)
    return [k for k in whitelist if k not in allowed]
