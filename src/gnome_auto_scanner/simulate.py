"""Simulated DS-940DWe backend for tests and tray demos without hardware."""

from __future__ import annotations

import threading
from pathlib import Path

from PIL import Image, ImageDraw

from gnome_auto_scanner.backend import ScanOutcome, ScanStatus
from gnome_auto_scanner.sane import ScanError


class SimulatedBackend:
    """Pretend a DS-940DWe is attached and optionally feed synthetic sheets."""

    name = "simulate"

    def __init__(
        self,
        *,
        connected: bool = True,
        auto_feed: bool = False,
        empty_polls_before_feed: int = 8,
    ) -> None:
        self.connected = connected
        self.auto_feed = auto_feed
        self.empty_polls_before_feed = empty_polls_before_feed
        self._polls = 0
        self._pending_sheets = 0
        self.device = "brother5:bus4;dev1"
        self.description = "Brother DS-940DW (simulated)"
        self.scan_calls = 0
        self.list_calls = 0

    def available(self) -> bool:
        return True

    def feed(self, sheets: int = 1) -> None:
        self._pending_sheets += max(0, sheets)

    def disconnect(self) -> None:
        self.connected = False

    def reconnect(self) -> None:
        self.connected = True

    def list_devices(
        self,
        timeout: float,
        cancel_event: threading.Event | None = None,
    ) -> list[tuple[str, str]]:
        self.list_calls += 1
        if not self.connected:
            return []
        return [(self.device, self.description)]

    def detect(
        self,
        explicit: str | None,
        timeout: float,
        cancel_event: threading.Event | None = None,
    ) -> tuple[str, str]:
        devices = self.list_devices(timeout, cancel_event)
        if explicit:
            for device, desc in devices:
                if device == explicit:
                    return device, desc
            raise ScanError(f"Configured scanner {explicit} is not currently available.")
        if not devices:
            raise ScanError("Brother DS-940DWe not found. Power it on and check `scanimage -L`.")
        return devices[0]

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
        if cancel_event is not None and cancel_event.is_set():
            return ScanOutcome(ScanStatus.CANCELLED, message="Scan cancelled")
        if not self.connected:
            return ScanOutcome(ScanStatus.DISCONNECTED, message="Scanner disconnected")
        if self._pending_sheets <= 0:
            self._polls += 1
            if self.auto_feed and self._polls > self.empty_polls_before_feed:
                self._pending_sheets += 1
                self._polls = 0
            else:
                return ScanOutcome(ScanStatus.EMPTY, stderr="Document feeder empty")
        self._pending_sheets -= 1
        work.mkdir(parents=True, exist_ok=True)
        pages: list[Path] = []
        sides = 2 if duplex else 1
        for index in range(1, sides + 1):
            path = work / f"page-{index}.png"
            _write_page(path, f"Simulated page {index}", mode)
            pages.append(path)
        return ScanOutcome(ScanStatus.SUCCESS, pages=pages)


def _write_page(path: Path, label: str, mode: str) -> None:
    color = (245, 245, 240) if mode != "gray" else (240, 240, 240)
    image = Image.new("RGB", (850, 1100), color)
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 40, 810, 1060), outline=(30, 30, 30), width=4)
    draw.text((80, 80), label, fill=(20, 20, 20))
    if mode == "gray":
        image = image.convert("L")
    image.save(path)
