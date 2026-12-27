"""Map engine status onto the six Style 1 tray icon states."""

from __future__ import annotations

import time
from collections.abc import Callable

from gnome_auto_scanner.engine import EngineState, EngineStatus
from gnome_auto_scanner.icons import TrayIconName

SAVED_FLASH_SECONDS = 2.5

_STATE_ICONS = {
    EngineState.WATCHING: TrayIconName.READY,
    EngineState.SCANNING: TrayIconName.SCANNING,
    EngineState.PAUSED: TrayIconName.PAUSED,
    EngineState.WAITING: TrayIconName.OFFLINE,
    EngineState.ERROR: TrayIconName.ERROR,
    EngineState.JAM: TrayIconName.ERROR,
}


class TrayIconController:
    def __init__(
        self,
        *,
        flash_seconds: float = SAVED_FLASH_SECONDS,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.flash_seconds = flash_seconds
        self._clock = clock or time.monotonic
        self._last_saved: str | None = None
        self._flash_until = 0.0
        self._flash_pending = False
        self.current = TrayIconName.READY

    def update(self, status: EngineStatus) -> TrayIconName:
        now = self._clock()
        saved_now = self._new_save(status)
        self._last_saved = status.last_saved
        if saved_now:
            # The engine records last_saved while still in SCANNING, then
            # returns to WATCHING. Arm the flash until Ready can show it.
            self._flash_pending = True

        if status.state != EngineState.WATCHING:
            # Empty-feeder polls briefly enter SCANNING. Keep the saved-flash
            # timer so Ready can show the check again if the poll finds no sheet.
            if status.state in (EngineState.PAUSED, EngineState.WAITING, EngineState.ERROR, EngineState.JAM):
                self._flash_until = 0.0
                self._flash_pending = False
            self.current = _STATE_ICONS[status.state]
            return self.current

        if self._flash_pending:
            self._flash_until = now + self.flash_seconds
            self._flash_pending = False

        if self._flash_until and now < self._flash_until:
            self.current = TrayIconName.SAVED
            return self.current

        self._flash_until = 0.0
        self.current = TrayIconName.READY
        return self.current

    def flash_remaining(self) -> float:
        if not self._flash_until:
            return 0.0
        return max(0.0, self._flash_until - self._clock())

    def _new_save(self, status: EngineStatus) -> bool:
        if not status.last_saved:
            return False
        if self._last_saved is None:
            return status.session_count > 0
        return status.last_saved != self._last_saved
