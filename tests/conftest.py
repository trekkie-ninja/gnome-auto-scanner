from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image

from gnome_auto_scanner.config import AppConfig
from gnome_auto_scanner.engine import ScanEngine
from gnome_auto_scanner.logutil import setup_logging


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += max(0.0, seconds)


def write_page(path: Path, color: tuple[int, int, int] = (20, 20, 20), blank: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fill = (255, 255, 255) if blank else color
    Image.new("RGB", (120, 160), fill).save(path)
    return path


@pytest.fixture
def xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    setup_logging(tmp_path / "state" / "gnome-auto-scanner" / "scanner.log")
    return tmp_path


@pytest.fixture
def output_dir(xdg: Path) -> Path:
    path = xdg / "scans"
    path.mkdir()
    return path


@pytest.fixture
def config(output_dir: Path) -> AppConfig:
    return AppConfig(
        output_dir=str(output_dir),
        poll_interval=0.2,
        sheet_timeout=5,
        reconnect_interval=1.0,
        retry_backoff_max=4.0,
        max_retries=3,
        paused=False,
    ).normalized()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


def make_engine(config: AppConfig, backend, clock: FakeClock, cache: Path) -> ScanEngine:
    return ScanEngine(
        config,
        backend,
        cache=cache,
        sleeper=clock.sleep,
        monotonic=clock.monotonic,
        persist=False,
    )
