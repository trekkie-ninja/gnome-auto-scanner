"""Continuous scanning state machine with graceful error recovery."""

from __future__ import annotations

import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path

from gnome_auto_scanner.backend import FeederState, ScanBackend, ScanOutcome, ScanStatus
from gnome_auto_scanner.config import AppConfig, save_config
from gnome_auto_scanner.logutil import get_logger
from gnome_auto_scanner.paths import cache_dir
from gnome_auto_scanner.pdf import apply_skip_blank, images_to_pdf, planned_name
from gnome_auto_scanner.sane import ScanError, looks_io_fault, looks_jam_or_cover

log = get_logger()


class EngineState(str, Enum):
    WATCHING = "watching"
    SCANNING = "scanning"
    PAUSED = "paused"
    WAITING = "waiting"
    ERROR = "error"
    JAM = "jam"


STATE_LABELS = {
    EngineState.WATCHING: "Watching / Ready",
    EngineState.SCANNING: "Scanning",
    EngineState.PAUSED: "Paused",
    EngineState.WAITING: "Waiting for Scanner",
    EngineState.ERROR: "Error (recoverable)",
    EngineState.JAM: "Jam / Cover Open",
}


@dataclass
class EngineStatus:
    state: EngineState
    scanner_name: str | None
    device: str | None
    session_count: int
    last_saved: str | None
    last_error: str | None
    paused: bool
    combine: bool
    stack_pages: int
    notifications: bool
    duplex: bool
    dpi: int
    mode: str
    skip_blank: bool
    retry_now_available: bool

    @property
    def label(self) -> str:
        return STATE_LABELS[self.state]


Listener = Callable[[EngineStatus], None]


class ScanEngine:
    def __init__(
        self,
        config: AppConfig,
        backend: ScanBackend,
        *,
        config_path: Path | None = None,
        cache: Path | None = None,
        sleeper: Callable[[float], None] | None = None,
        monotonic: Callable[[], float] | None = None,
        persist: bool = True,
    ) -> None:
        self.config = config.normalized()
        self.backend = backend
        self.config_path = config_path
        self.cache = cache or cache_dir()
        self.cache.mkdir(parents=True, exist_ok=True)
        self._sleeper = sleeper
        self._monotonic = monotonic or time.monotonic
        self._persist = persist

        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._cancel_scan = threading.Event()
        self._thread: threading.Thread | None = None
        self._listeners: list[Listener] = []

        self._state = EngineState.PAUSED if self.config.paused else EngineState.WATCHING
        self._paused = bool(self.config.paused)
        self._scan_once = False
        self._retry_now = False
        self._reconnect_now = False
        self._finalize_stack = False
        self._discard_stack = False

        self._scanner_name: str | None = None
        self._device: str | None = None
        self._session_count = 0
        self._file_seq = 0
        self._last_saved: str | None = None
        self._click_notice: str | None = None
        self._last_error: str | None = None
        self._retry_count = 0
        self._next_attempt = 0.0
        self._waiting_announced = False
        self._jam_announced = False
        self._empty_announced = False

        self._work = self.cache / "sheet"
        self._stack_dir = self.cache / "stack"
        self._stack_dir.mkdir(parents=True, exist_ok=True)
        self._stack: list[Path] = self._restore_stack()

    def add_listener(self, listener: Listener) -> None:
        with self._lock:
            self._listeners.append(listener)

    def snapshot(self) -> EngineStatus:
        with self._lock:
            return EngineStatus(
                state=self._state,
                scanner_name=self._scanner_name,
                device=self._device,
                session_count=self._session_count,
                last_saved=self._last_saved,
                last_error=self._last_error,
                paused=self._paused,
                combine=self.config.combine,
                stack_pages=len(self._stack),
                notifications=self.config.notifications,
                duplex=self.config.duplex,
                dpi=self.config.dpi,
                mode=self.config.mode,
                skip_blank=self.config.skip_blank,
                retry_now_available=self._state
                in (EngineState.ERROR, EngineState.WAITING, EngineState.JAM),
            )

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self.run_forever, name="scan-engine", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 8.0) -> None:
        self._stop.set()
        self._cancel_scan.set()
        self._wake.set()
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        self._cleanup_work()
        log.info("engine stopped")

    def run_forever(self) -> None:
        log.info("engine started duplex=%s dpi=%s mode=%s", self.config.duplex, self.config.dpi, self.config.mode)
        while not self._stop.is_set():
            try:
                self.step()
            except Exception as exc:
                log.exception("engine loop recovered from unexpected error: %s", exc)
                self._enter_error(f"Unexpected error: {exc}")
                self._sleep(self._backoff_seconds())
        self._cleanup_work()

    def step(self) -> None:
        """Run one recovery-aware iteration. Tests drive the engine with this."""
        if self._stop.is_set():
            return
        self._handle_stack_requests()
        if self._stop.is_set():
            return
        if self._cancel_scan.is_set():
            # A reconnect, pause, or retry asked the previous scanimage to die.
            # Clear the flag so this new probe can run.
            self._cancel_scan.clear()

        paused = self._paused
        scan_once = self._scan_once
        if paused and not scan_once:
            self._set_state(EngineState.PAUSED)
            self._sleep(0.2)
            return

        now = self._monotonic()
        if now < self._next_attempt and not (self._retry_now or self._reconnect_now or scan_once):
            self._sleep(min(0.2, self._next_attempt - now))
            return

        self._retry_now = False
        resolved = self._resolve_device()
        if resolved is None:
            return
        device, _desc = resolved
        self._reconnect_now = False

        feeder = self._probe_feeder(device)
        if feeder == FeederState.DISCONNECTED:
            self._enter_waiting("Scanner disconnected")
            self._schedule(self._reconnect_delay())
            return
        if feeder == FeederState.EMPTY and not scan_once:
            self._note_empty_feeder()
            return

        # Show Scanning only when paper is confirmed, or for an explicit scan-once.
        # Empty fallback polls must not flicker Watching -> Scanning -> Watching.
        if self._state != EngineState.JAM and (feeder == FeederState.LOADED or scan_once):
            self._set_state(EngineState.SCANNING)
        self._cancel_scan.clear()
        try:
            outcome = self.backend.scan_sheet(
                device=device,
                duplex=self.config.duplex,
                dpi=self.config.dpi,
                mode=self.config.mode,
                work=self._work,
                timeout=self.config.sheet_timeout,
                cancel_event=self._cancel_scan,
            )
        except Exception as exc:
            log.exception("scan_sheet raised: %s", exc)
            self._cleanup_work()
            self._enter_error(f"Scan failed: {exc}")
            self._schedule(self._backoff_seconds())
            return

        if self._stop.is_set() or outcome.status == ScanStatus.CANCELLED:
            self._cleanup_work()
            if self._reconnect_now or self._retry_now:
                self._cancel_scan.clear()
                return
            if outcome.status == ScanStatus.CANCELLED and not self._stop.is_set() and not self._paused:
                self._sleep(0.05)
            return

        self._handle_outcome(outcome)

    def pause(self) -> None:
        with self._lock:
            self._paused = True
            self._scan_once = False
            self.config = replace(self.config, paused=True)
        self._cancel_inflight()
        self._persist_config()
        self._wake.set()
        log.info("paused")
        self._emit()

    def resume(self) -> None:
        with self._lock:
            self._paused = False
            self.config = replace(self.config, paused=False)
            if self._state == EngineState.PAUSED:
                self._state = EngineState.WATCHING
        self._cancel_inflight()
        self._persist_config()
        self._wake.set()
        log.info("resumed")
        self._emit()

    def scan_once(self) -> None:
        with self._lock:
            self._scan_once = True
        self._wake.set()
        log.info("scan once requested")

    def request_click_scan(self) -> str:
        """Wake the loop for an immediate feed/scan from a tray left-click."""
        with self._lock:
            if self._paused:
                self._click_notice = "paused"
                log.info("click-to-scan ignored; watching is paused")
                return "paused"
            if self._state == EngineState.SCANNING:
                self._click_notice = "busy"
                log.info("click-to-scan ignored; a scan is already running")
                return "busy"
            self._scan_once = True
            self._retry_now = True
            self._reconnect_now = True
            self._next_attempt = 0.0
            self._click_notice = "requested"
        self._wake.set()
        log.info("click-to-scan requested")
        return "requested"

    def reload_config(self, config: AppConfig) -> AppConfig:
        with self._lock:
            previous_backend = self.config.backend
            self.config = config.normalized()
            self._paused = bool(self.config.paused)
        self._persist_config()
        self._wake.set()
        self._emit()
        log.info(
            "config reloaded backend=%s click_to_scan=%s pattern=%s",
            self.config.backend,
            self.config.click_to_scan,
            self.config.filename_pattern,
        )
        if previous_backend != self.config.backend:
            log.info("backend changed from %s to %s", previous_backend, self.config.backend)
            self._forget_device()
        elif self.config.device and self._device and self.config.device != self._device:
            self._forget_device()
        return self.config

    def request_retry(self) -> None:
        self.retry_now()

    def request_reconnect(self) -> None:
        self.reconnect()

    def retry_now(self) -> None:
        with self._lock:
            self._retry_now = True
            self._next_attempt = 0.0
        self._cancel_inflight()
        self._wake.set()
        log.info("retry requested")

    def reconnect(self) -> None:
        with self._lock:
            self._reconnect_now = True
            self._retry_now = True
            self._next_attempt = 0.0
            self._last_error = None
            self._jam_announced = False
            self._waiting_announced = False
            if self._state in (EngineState.JAM, EngineState.ERROR, EngineState.WAITING):
                self._state = EngineState.PAUSED if self._paused else EngineState.WATCHING
        self._cancel_inflight()
        self._wake.set()
        log.info("reconnect requested")
        self._emit()

    def _cancel_inflight(self) -> None:
        self._cancel_scan.set()
        cancel = getattr(self.backend, "cancel", None)
        if callable(cancel):
            try:
                cancel()
            except Exception:
                log.exception("failed to cancel in-flight scanner process")

    def request_finalize_stack(self) -> None:
        with self._lock:
            self._finalize_stack = True
        self._wake.set()

    def request_discard_stack(self) -> None:
        with self._lock:
            self._discard_stack = True
        self._wake.set()

    def update_config(self, **changes) -> AppConfig:
        with self._lock:
            data = self.config.normalized()
            for key, value in changes.items():
                if hasattr(data, key):
                    setattr(data, key, value)
            self.config = data.normalized()
            if "paused" in changes:
                self._paused = self.config.paused
            if "combine" in changes and not self.config.combine and self._stack:
                # Leaving combine mode keeps held pages until finalize/discard.
                pass
        self._persist_config()
        self._wake.set()
        self._emit()
        return self.config

    def finalize_stack(self) -> Path | None:
        with self._lock:
            pages = list(self._stack)
        if not pages:
            log.info("finalize requested with an empty stack")
            return None
        dest = self._next_pdf_path()
        saved = images_to_pdf(pages, dest, work_dir=self.cache)
        with self._lock:
            self._stack.clear()
            self._session_count += 1
            self._last_saved = str(saved)
        self._clear_stack_dir()
        log.info("finalized combined PDF %s pages=%s", saved, len(pages))
        self._emit()
        return saved

    def discard_stack(self) -> None:
        with self._lock:
            count = len(self._stack)
            self._stack.clear()
        self._clear_stack_dir()
        log.info("discarded combined stack pages=%s", count)
        self._emit()

    def _handle_outcome(self, outcome: ScanOutcome) -> None:
        if outcome.status == ScanStatus.EMPTY:
            self._note_empty_feeder()
            return

        self._empty_announced = False

        if outcome.status == ScanStatus.BUSY:
            if self._state == EngineState.JAM:
                self._enter_jam(outcome.message or "Scanner is busy after a jam or cover-open error")
                self._schedule(self._jam_delay())
                return
            log.info("scanner busy: %s", outcome.message)
            self._set_state(EngineState.WATCHING)
            self._schedule(self.config.poll_interval)
            return

        if outcome.status == ScanStatus.JAM or self._should_treat_as_jam(outcome):
            self._cleanup_work()
            self._enter_jam(outcome.message or "Paper jam or cover open")
            self._schedule(self._jam_delay())
            return

        if outcome.status == ScanStatus.DISCONNECTED:
            self._cleanup_work()
            self._enter_waiting(outcome.message or "Scanner disconnected")
            self._schedule(self._reconnect_delay())
            return

        if outcome.status in (ScanStatus.TIMEOUT, ScanStatus.TRANSIENT, ScanStatus.CORRUPT):
            self._cleanup_work()
            detail = outcome.message or outcome.status.value
            if outcome.stderr:
                log.error(
                    "scan failure status=%s rc=%s message=%s stderr=%s",
                    outcome.status.value,
                    outcome.returncode,
                    detail,
                    outcome.stderr.strip(),
                )
            self._enter_error(detail)
            self._schedule(self._backoff_seconds())
            return

        if outcome.status != ScanStatus.SUCCESS:
            self._cleanup_work()
            self._enter_error(outcome.message or "Unknown scan failure")
            self._schedule(self._backoff_seconds())
            return

        try:
            self._save_pages(outcome.pages)
        except Exception as exc:
            log.exception("failed to save scan: %s", exc)
            self._cleanup_work()
            self._enter_error(f"Failed to save PDF: {exc}")
            self._schedule(self._backoff_seconds())
            return

        self._cleanup_work()
        self._retry_count = 0
        self._last_error = None
        self._clear_jam_if_needed()
        with self._lock:
            if self._scan_once:
                self._scan_once = False
        if self._paused:
            self._set_state(EngineState.PAUSED)
        else:
            self._set_state(EngineState.WATCHING)

    def _save_pages(self, pages: list[Path]) -> None:
        expected = 2 if self.config.duplex else 1
        if self.config.duplex and len(pages) < expected:
            log.warning("duplex sheet produced %s page; saving captured side", len(pages))
        kept = apply_skip_blank(pages, self.config.skip_blank, self.config.blank_coverage)
        if not kept:
            log.info("skipped a blank sheet")
            with self._lock:
                self._session_count += 1
            self._emit()
            return
        if self.config.combine:
            self._hold_sheet(kept)
            return
        dest = self._next_pdf_path()
        saved = images_to_pdf(kept, dest, work_dir=self.cache)
        with self._lock:
            self._session_count += 1
            self._last_saved = str(saved)
        log.info("saved %s pages=%s", saved, len(kept))
        self._emit()

    def _hold_sheet(self, pages: list[Path]) -> None:
        self._stack_dir.mkdir(parents=True, exist_ok=True)
        held: list[Path] = []
        with self._lock:
            start = len(self._stack)
        for offset, page in enumerate(pages, start=1):
            dest = self._stack_dir / f"keep-{start + offset:04d}.png"
            shutil.copy2(page, dest)
            held.append(dest)
        with self._lock:
            self._stack.extend(held)
            self._session_count += 1
            total = len(self._stack)
        log.info("held sheet pages=%s stack_pages=%s", len(held), total)
        self._emit()

    def _resolve_device(self) -> tuple[str, str] | None:
        configured = self.config.device or None
        cached = self._device
        if cached and not self._reconnect_now and (not configured or configured == cached):
            return cached, self._scanner_name or cached
        try:
            device, desc = self.backend.detect(
                configured,
                timeout=self.config.list_timeout,
                cancel_event=self._cancel_scan,
            )
        except ScanError as exc:
            if self._stop.is_set() or self._cancel_scan.is_set():
                if not self._stop.is_set() and not (self._retry_now or self._reconnect_now):
                    self._sleep(0.05)
                return None
            self._enter_waiting(str(exc))
            self._schedule(self._reconnect_delay())
            return None
        except Exception as exc:
            log.exception("device detection failed: %s", exc)
            self._enter_waiting(f"Device detection failed: {exc}")
            self._schedule(self._reconnect_delay())
            return None

        with self._lock:
            previous_waiting = self._state == EngineState.WAITING
            self._device = device
            self._scanner_name = desc
        if previous_waiting:
            log.info("scanner reconnected device=%s name=%s", device, desc)
            self._last_error = None
            self._retry_count = 0
            self._waiting_announced = False
        return device, desc

    def _probe_feeder(self, device: str) -> FeederState | None:
        probe = getattr(self.backend, "probe_feeder", None)
        if not callable(probe):
            return None
        try:
            result = probe(device, timeout=2.0)
        except Exception:
            log.exception("feeder probe failed; falling back to scan")
            return None
        if result is None or isinstance(result, FeederState):
            return result
        try:
            return FeederState(str(result))
        except ValueError:
            return None

    def _note_empty_feeder(self) -> None:
        self._cleanup_work()
        self._retry_count = 0
        self._clear_jam_if_needed()
        if not self._empty_announced:
            log.info("feeder empty; polling quietly")
            self._empty_announced = True
        if self._paused and not self._scan_once:
            self._set_state(EngineState.PAUSED)
        else:
            self._set_state(EngineState.WATCHING)
        self._schedule(self.config.poll_interval)

    def _forget_device(self) -> None:
        with self._lock:
            self._device = None
            self._scanner_name = None

    def _handle_stack_requests(self) -> None:
        finalize = False
        discard = False
        with self._lock:
            if self._finalize_stack:
                finalize = True
                self._finalize_stack = False
            if self._discard_stack:
                discard = True
                self._discard_stack = False
        if discard:
            self.discard_stack()
        if finalize:
            try:
                self.finalize_stack()
            except Exception as exc:
                log.exception("failed to finalize stack: %s", exc)
                self._enter_error(f"Failed to write combined PDF: {exc}")

    def _should_treat_as_jam(self, outcome: ScanOutcome) -> bool:
        blob = f"{outcome.message}\n{outcome.stderr}"
        if looks_jam_or_cover(blob):
            return True
        # After a jam the DS-940DWe often stays enumerated but scanimage fails
        # with Invalid argument or Error during device I/O until the staple is
        # cleared, the cover is closed, or the scanner is power-cycled.
        if self._state == EngineState.JAM and (
            outcome.status in (ScanStatus.DISCONNECTED, ScanStatus.TRANSIENT, ScanStatus.TIMEOUT)
            or looks_io_fault(blob)
        ):
            return True
        return False

    def _enter_jam(self, message: str) -> None:
        with self._lock:
            self._state = EngineState.JAM
            self._last_error = message
        if not self._jam_announced:
            log.warning("jam or cover open: %s", message)
            self._jam_announced = True
        self._emit()

    def _clear_jam_if_needed(self) -> None:
        if self._state != EngineState.JAM and not self._jam_announced:
            return
        if self._jam_announced:
            log.info("scanner recovered from jam or cover-open error")
        self._jam_announced = False
        self._last_error = None

    def _jam_delay(self) -> float:
        if self._retry_now or self._reconnect_now:
            return 0.0
        return self.config.reconnect_interval

    def _enter_waiting(self, message: str) -> None:
        with self._lock:
            self._state = EngineState.WAITING
            self._scanner_name = None
            self._device = None
            self._last_error = message
        if not self._waiting_announced:
            log.warning("waiting for scanner: %s", message)
            self._waiting_announced = True
        self._emit()

    def _enter_error(self, message: str) -> None:
        with self._lock:
            self._state = EngineState.ERROR
            self._last_error = message
            self._retry_count += 1
            count = self._retry_count
        log.error("recoverable error retry=%s message=%s", count, message)
        self._emit()

    def _set_state(self, state: EngineState) -> None:
        with self._lock:
            changed = self._state != state
            self._state = state
        if changed:
            log.info("state=%s", state.value)
        self._emit()

    def _backoff_seconds(self) -> float:
        with self._lock:
            attempt = max(1, self._retry_count)
        delay = min(self.config.retry_backoff_max, float(2 ** (attempt - 1)))
        if attempt > self.config.max_retries:
            delay = self.config.retry_backoff_max
        return delay

    def _reconnect_delay(self) -> float:
        if self._reconnect_now:
            return 0.0
        return self.config.reconnect_interval

    def _schedule(self, seconds: float) -> None:
        self._next_attempt = self._monotonic() + max(0.0, seconds)
        self._sleep(seconds)

    def _sleep(self, seconds: float) -> None:
        if seconds <= 0:
            return
        if self._sleeper is not None:
            self._sleeper(seconds)
            return
        end = self._monotonic() + seconds
        while not self._stop.is_set():
            remaining = end - self._monotonic()
            if remaining <= 0:
                return
            if self._wake.wait(timeout=min(0.1, remaining)):
                self._wake.clear()
                return

    def _next_pdf_path(self) -> Path:
        with self._lock:
            self._file_seq += 1
            seq = self._file_seq
            pattern = self.config.filename_pattern
            outdir = self.config.output_path()
        outdir.mkdir(parents=True, exist_ok=True)
        return planned_name(outdir, pattern=pattern, seq=seq)

    def _persist_config(self) -> None:
        if not self._persist:
            return
        try:
            save_config(self.config, self.config_path)
        except OSError as exc:
            log.error("failed to save config: %s", exc)

    def _emit(self) -> None:
        status = self.snapshot()
        listeners: list[Listener]
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(status)
            except Exception:
                log.exception("status listener failed")

    def _cleanup_work(self) -> None:
        shutil.rmtree(self._work, ignore_errors=True)

    def _restore_stack(self) -> list[Path]:
        if not self._stack_dir.exists():
            return []
        pages = sorted(self._stack_dir.glob("keep-*.png"))
        if pages:
            log.info("restored %s held stack pages", len(pages))
        return pages

    def _clear_stack_dir(self) -> None:
        if self._stack_dir.exists():
            for path in self._stack_dir.glob("*"):
                path.unlink(missing_ok=True)
