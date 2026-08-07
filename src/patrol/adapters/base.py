from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from patrol.campaign import CampaignSpec, LaunchBlock
from patrol.state import CampaignState, RunRecord


@dataclass
class LaunchResult:
    ok: bool
    tmux_session: str | None
    run_dir: str | None
    message: str
    dry_run: bool = False


class ExperimentAdapter(ABC):
    def __init__(self, spec: CampaignSpec) -> None:
        self.spec = spec

    @abstractmethod
    def launch(self, block: LaunchBlock, *, gpu: int, dry_run: bool = False) -> LaunchResult:
        raise NotImplementedError

    @abstractmethod
    def sync_registry(self) -> str:
        raise NotImplementedError
