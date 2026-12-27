from __future__ import annotations

import threading
from pathlib import Path

from gnome_auto_scanner.backend import FeederState, ScanOutcome, ScanStatus
from gnome_auto_scanner.sane import ScanError
from tests.conftest import write_page


class ScriptedBackend:
    def __init__(self) -> None:
        self.connected = True
        self.device = "brother5:usb:001"
        self.description = "Brother DS-940DW"
        self.outcomes: list[ScanOutcome | Exception] = []
        self.detect_errors: list[Exception] = []
        self.scan_calls = 0
        self.detect_calls = 0
        self.last_scan_kwargs: dict | None = None

    def queue(self, outcome: ScanOutcome | Exception) -> None:
        self.outcomes.append(outcome)

    def list_devices(self, timeout, cancel_event=None):
        if not self.connected:
            return []
        return [(self.device, self.description)]

    def detect(self, explicit, timeout, cancel_event=None):
        self.detect_calls += 1
        if self.detect_errors:
            raise self.detect_errors.pop(0)
        if not self.connected:
            raise ScanError("Brother DS-940DWe not found. Power it on and check `scanimage -L`.")
        if explicit and explicit != self.device:
            raise ScanError(f"Configured scanner {explicit} is not currently available.")
        return self.device, self.description

    def scan_sheet(
        self,
        device: str,
        duplex: bool,
        dpi: int,
        mode: str,
        work: Path,
        timeout: float,
        cancel_event: threading.Event | None = None,
    ) -> ScanOutcome:
        self.scan_calls += 1
        self.last_scan_kwargs = {
            "device": device,
            "duplex": duplex,
            "dpi": dpi,
            "mode": mode,
            "timeout": timeout,
        }
        if cancel_event is not None and cancel_event.is_set():
            return ScanOutcome(ScanStatus.CANCELLED, message="Scan cancelled")
        if not self.outcomes:
            return ScanOutcome(ScanStatus.EMPTY, stderr="Document feeder empty")
        item = self.outcomes.pop(0)
        if isinstance(item, Exception):
            raise item
        if item.status == ScanStatus.SUCCESS and not item.pages:
            work.mkdir(parents=True, exist_ok=True)
            pages = []
            count = 2 if duplex else 1
            for index in range(1, count + 1):
                pages.append(write_page(work / f"page-{index}.png"))
            item.pages = pages
        return item


class ProbeBackend(ScriptedBackend):
    def __init__(self) -> None:
        super().__init__()
        self.device = "airscan:e1:Brother DS-940DWe (USB)"
        self.description = "Brother DS-940DWe (USB)"
        self.feeder = FeederState.EMPTY
        self.probe_calls = 0

    def probe_feeder(self, device, timeout=2.0):
        self.probe_calls += 1
        return self.feeder


class HungBackend(ScriptedBackend):
    def __init__(self) -> None:
        super().__init__()
        self.started = threading.Event()
        self.cancelled = threading.Event()
        self.cancel_calls = 0
        self.release_success = False

    def cancel(self) -> None:
        self.cancel_calls += 1
        self.cancelled.set()

    def scan_sheet(self, device, duplex, dpi, mode, work, timeout, cancel_event=None):
        self.scan_calls += 1
        if self.release_success and self.cancelled.is_set():
            work.mkdir(parents=True, exist_ok=True)
            pages = [write_page(work / "page-1.png"), write_page(work / "page-2.png")]
            return ScanOutcome(ScanStatus.SUCCESS, pages=pages)
        self.started.set()
        while True:
            if (cancel_event is not None and cancel_event.is_set()) or self.cancelled.is_set():
                self.cancelled.set()
                return ScanOutcome(ScanStatus.CANCELLED, message="Scan cancelled")
            threading.Event().wait(0.05)
