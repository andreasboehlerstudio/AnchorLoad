"""Check published AnchorLoad releases. Installation is handled by the user."""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, auto
import re

from app.config.constants import APP_VERSION
from app.models.task import TaskError
from app.signal import Signal
from app.update import fetchRelease, isNewer


class UpdateState(IntEnum):
    IDLE = auto()
    CHECKING = auto()
    AVAILABLE = auto()
    DOWNLOADING = auto()
    READY = auto()
    FAILED = auto()


@dataclass(frozen=True)
class UpdateInfo:
    targetId: str = "app"
    label: str = "AnchorLoad"
    currentVersion: str = APP_VERSION
    latestVersion: str = ""
    state: UpdateState = UpdateState.IDLE
    progress: float = 0
    error: TaskError | None = None


class UpdateService:
    changed = Signal(object)

    def __init__(self, coroutineRunner):
        self._runner = coroutineRunner
        self._app = UpdateInfo()

    def infoById(self, targetId):
        return self._app if targetId == "app" else None

    def check(self):
        if self._app.state == UpdateState.CHECKING:
            return
        self._set(UpdateInfo(state=UpdateState.CHECKING))
        self._runner.submit(fetchRelease(), done=self._found, failed=self._failed)

    def _found(self, release):
        if not re.fullmatch(r"[vV]?\d+(?:\.\d+){1,3}(?:[-+][\w.-]+)?", release.version):
            self._failed(None)
            return
        state = UpdateState.AVAILABLE if isNewer(APP_VERSION, release.version) else UpdateState.IDLE
        self._set(UpdateInfo(latestVersion=release.version, state=state))

    def _failed(self, _error):
        self._set(UpdateInfo(error=TaskError("Die AnchorLoad-Veröffentlichungen sind nicht erreichbar.")))

    def _set(self, info):
        self._app = info
        self.changed.emit(info)
