"""Application entry point for the tray service and headless engine."""

from __future__ import annotations

import argparse
import signal
import sys
from pathlib import Path

from gnome_auto_scanner.backend import SaneBackend
from gnome_auto_scanner.config import ensure_config, load_config
from gnome_auto_scanner.engine import ScanEngine
from gnome_auto_scanner.logutil import setup_logging
from gnome_auto_scanner.paths import cache_dir, config_file, log_file
from gnome_auto_scanner.simulate import SimulatedBackend


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="gnome-auto-scanner",
        description=(
            "Background continuous scanning for the Brother DS-940DWe. "
            "Defaults to duplex, 300 DPI, color, one PDF per sheet."
        ),
    )
    parser.add_argument("--headless", action="store_true", help="Run the engine without a tray icon.")
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="Use a simulated DS-940DWe. Useful for UI testing without hardware.",
    )
    parser.add_argument(
        "--simulate-feed",
        action="store_true",
        help="With --simulate, automatically feed sheets after a few empty polls.",
    )
    parser.add_argument("--list", action="store_true", help="List SANE devices and exit.")
    parser.add_argument("--config", type=Path, help="Override the config.toml path.")
    parser.add_argument("--once", action="store_true", help="Scan one sheet and exit (headless).")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    log = setup_logging()
    config_path = args.config.expanduser() if args.config else config_file()
    if args.config is None:
        config = ensure_config(config_path)
    else:
        if not config_path.exists():
            from gnome_auto_scanner.config import AppConfig, save_config

            save_config(AppConfig(), config_path)
        config = load_config(config_path)
    cache_dir().mkdir(parents=True, exist_ok=True)

    if args.simulate:
        backend = SimulatedBackend(auto_feed=True, empty_polls_before_feed=8)
    else:
        backend = SaneBackend()

    if args.list:
        try:
            devices = backend.list_devices(timeout=config.list_timeout)
        except Exception as exc:
            print(f"gnome-auto-scanner: {exc}", file=sys.stderr)
            return 1
        if not devices:
            print("No scanners were identified.")
            return 0
        for device, desc in devices:
            print(f"{device}  —  {desc}")
        return 0

    engine = ScanEngine(config, backend, config_path=config_path, persist=True)
    log.info("logging to %s", log_file())

    if args.once:
        return _run_once(engine)

    if args.headless:
        return _run_headless(engine)

    try:
        from gnome_auto_scanner.tray import run_tray
    except Exception as exc:
        log.error("Tray UI unavailable (%s); falling back to headless mode", exc)
        return _run_headless(engine)

    def _stop(signum, frame):
        engine.stop()
        try:
            from gi.repository import Gtk

            Gtk.main_quit()
        except Exception:
            pass

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    engine.start()
    try:
        run_tray(engine)
    finally:
        engine.stop()
    return 0


def _run_headless(engine: ScanEngine) -> int:
    stop = {"flag": False}

    def _stop(signum, frame):
        stop["flag"] = True
        engine.stop()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    engine.start()
    try:
        while not stop["flag"]:
            signal.pause()
    finally:
        engine.stop()
    return 0


def _run_once(engine: ScanEngine) -> int:
    engine.scan_once()
    engine.resume()
    for _ in range(400):
        engine.step()
        status = engine.snapshot()
        if status.session_count > 0:
            return 0
        if status.state.value == "error":
            print(status.last_error or "scan failed", file=sys.stderr)
            return 1
    print("gnome-auto-scanner: timed out waiting for a sheet", file=sys.stderr)
    return 1
