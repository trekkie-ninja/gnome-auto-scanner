"""scanimage subprocess control with timeouts and process cleanup."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Protocol

from gnome_auto_scanner.devices import detect_device, parse_device_list
from gnome_auto_scanner.escl import (
    discover_ipp_usb_ports,
    fetch_scanner_status,
    is_airscan_usb,
    is_connection_refused,
    parse_adf_state,
)
from gnome_auto_scanner.logutil import get_logger
from gnome_auto_scanner.pdf import natural_key, validate_image
from gnome_auto_scanner.sane import (
    ScanError,
    allowed_dpi,
    feeder_empty,
    looks_busy,
    looks_disconnected,
    looks_io_fault,
    looks_jam_or_cover,
    mode_for,
    source_for,
)

log = get_logger()


class ScanStatus(str, Enum):
    SUCCESS = "success"
    EMPTY = "empty"
    DISCONNECTED = "disconnected"
    BUSY = "busy"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    TRANSIENT = "transient"
    CORRUPT = "corrupt"
    JAM = "jam"


class FeederState(str, Enum):
    EMPTY = "empty"
    LOADED = "loaded"
    DISCONNECTED = "disconnected"


@dataclass
class CommandResult:
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    cancelled: bool = False

    @property
    def output(self) -> str:
        return f"{self.stdout or ''}\n{self.stderr or ''}"


@dataclass
class ScanOutcome:
    status: ScanStatus
    pages: list[Path] = field(default_factory=list)
    message: str = ""
    returncode: int | None = None
    stderr: str = ""


class CommandRunner(Protocol):
    def run(
        self,
        cmd: list[str],
        timeout: float,
        cancel_event: threading.Event | None = None,
    ) -> CommandResult: ...


def terminate_process(proc: subprocess.Popen, grace: float = 3.0) -> None:
    """Stop a hung scanimage process without leaving zombies."""
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
    except ProcessLookupError:
        return
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return
        time.sleep(0.05)
    try:
        proc.kill()
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        log.error("scanimage pid %s did not exit after SIGKILL", proc.pid)


class SubprocessRunner:
    """Run a command, honouring timeout and cooperative cancellation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: subprocess.Popen | None = None
        self._cancel_requested = False

    def cancel_active(self) -> None:
        with self._lock:
            self._cancel_requested = True
            proc = self._active
        if proc is not None:
            self._stop_group(proc)

    def run(
        self,
        cmd: list[str],
        timeout: float,
        cancel_event: threading.Event | None = None,
    ) -> CommandResult:
        log.debug("exec %s", " ".join(cmd))
        with self._lock:
            # A cancel applies only to the call that is starting now.
            self._cancel_requested = False
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
        except FileNotFoundError as exc:
            raise ScanError(f"{cmd[0]} is not installed or not on PATH") from exc
        except OSError as exc:
            raise ScanError(f"Failed to start {cmd[0]}: {exc}") from exc

        with self._lock:
            self._active = proc
            cancelled_during_start = self._cancel_requested
        if cancelled_during_start:
            self._stop_group(proc)

        deadline = time.monotonic() + max(0.1, timeout)
        try:
            while True:
                if self._was_cancelled(cancel_event):
                    self._stop_group(proc)
                    stdout, stderr = self._drain(proc)
                    self._reap(proc)
                    return CommandResult(proc.returncode or -signal.SIGTERM, stdout, stderr, cancelled=True)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._stop_group(proc)
                    stdout, stderr = self._drain(proc)
                    self._reap(proc)
                    return CommandResult(proc.returncode or -signal.SIGKILL, stdout, stderr, timed_out=True)
                try:
                    stdout, stderr = proc.communicate(timeout=min(0.2, remaining))
                    self._reap(proc)
                    if self._was_cancelled(cancel_event):
                        return CommandResult(proc.returncode or -signal.SIGTERM, stdout or "", stderr or "", cancelled=True)
                    return CommandResult(proc.returncode or 0, stdout or "", stderr or "")
                except subprocess.TimeoutExpired:
                    continue
        finally:
            self._reap(proc)
            with self._lock:
                if self._active is proc:
                    self._active = None
                self._cancel_requested = False

    def _was_cancelled(self, cancel_event: threading.Event | None) -> bool:
        if cancel_event is not None and cancel_event.is_set():
            return True
        with self._lock:
            return self._cancel_requested

    def _reap(self, proc: subprocess.Popen) -> None:
        if proc.poll() is None:
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                terminate_process(proc, grace=0.2)
        else:
            try:
                proc.wait(timeout=0)
            except Exception:
                pass

    def _stop_group(self, proc: subprocess.Popen) -> None:
        if proc.poll() is not None:
            return
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            terminate_process(proc)
            return
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return
            time.sleep(0.05)
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            terminate_process(proc, grace=0.2)

    def _drain(self, proc: subprocess.Popen) -> tuple[str, str]:
        try:
            stdout, stderr = proc.communicate(timeout=2)
            return stdout or "", stderr or ""
        except subprocess.TimeoutExpired:
            terminate_process(proc, grace=0.2)
            try:
                stdout, stderr = proc.communicate(timeout=1)
                return stdout or "", stderr or ""
            except Exception:
                return "", ""


class ScanBackend(Protocol):
    name: str

    def available(self) -> bool: ...

    def list_devices(
        self,
        timeout: float,
        cancel_event: threading.Event | None = None,
    ) -> list[tuple[str, str]]: ...

    def detect(
        self,
        explicit: str | None,
        timeout: float,
        cancel_event: threading.Event | None = None,
    ) -> tuple[str, str]: ...

    def scan_sheet(
        self,
        device: str,
        duplex: bool,
        dpi: int,
        mode: str,
        work: Path,
        timeout: float,
        cancel_event: threading.Event | None = None,
    ) -> ScanOutcome: ...

    def probe_feeder(
        self,
        device: str,
        timeout: float = 2.0,
    ) -> FeederState | None: ...


class SaneBackend:
    """SANE/`scanimage` backend, including Brother DS-940DWe brother5/airscan support."""

    name = "sane"

    def __init__(
        self,
        runner: CommandRunner | None = None,
        *,
        status_fetcher=None,
        port_finder=None,
    ) -> None:
        self.runner = runner or SubprocessRunner()
        self._status_fetcher = status_fetcher or fetch_scanner_status
        self._port_finder = port_finder or discover_ipp_usb_ports
        self._escl_port: int | None = None
        self._last_description = ""

    def cancel(self) -> None:
        """Stop only the scanimage process that is running right now."""
        cancel = getattr(self.runner, "cancel_active", None)
        if callable(cancel):
            cancel()

    def available(self) -> bool:
        from shutil import which

        return which("scanimage") is not None

    def list_devices(
        self,
        timeout: float,
        cancel_event: threading.Event | None = None,
    ) -> list[tuple[str, str]]:
        result = self.runner.run(
            ["scanimage", "-L"],
            timeout=timeout,
            cancel_event=cancel_event,
        )
        if result.cancelled:
            raise ScanError("Device listing cancelled")
        if result.timed_out:
            raise ScanError("scanimage -L timed out")
        return parse_device_list(result.output)

    def detect(
        self,
        explicit: str | None,
        timeout: float,
        cancel_event: threading.Event | None = None,
    ) -> tuple[str, str]:
        devices = self.list_devices(timeout, cancel_event)
        device, description = detect_device(devices, explicit)
        self._last_description = description
        return device, description

    def probe_feeder(self, device: str, timeout: float = 2.0) -> FeederState | None:
        """Cheap ADF check for local airscan USB devices. None means fall back to scan_sheet."""
        if not is_airscan_usb(device, self._last_description):
            return None
        ports = []
        if self._escl_port is not None:
            ports.append(self._escl_port)
        try:
            for port in self._port_finder(timeout):
                if port not in ports:
                    ports.append(port)
        except Exception:
            log.debug("ipp-usb port discovery failed", exc_info=True)
        if not ports:
            ports = [60000]

        last_error: Exception | None = None
        refused = 0
        for port in ports:
            try:
                xml_text = self._status_fetcher(port, timeout)
            except Exception as exc:
                last_error = exc
                if is_connection_refused(exc):
                    refused += 1
                    continue
                log.debug("eSCL ScannerStatus failed on port %s: %s", port, exc)
                continue
            adf_state = parse_adf_state(xml_text)
            if not adf_state:
                return None
            self._escl_port = port
            if adf_state == "ScannerAdfEmpty":
                return FeederState.EMPTY
            return FeederState.LOADED

        if refused and refused == len(ports):
            self._escl_port = None
            return FeederState.DISCONNECTED
        if last_error is not None:
            log.debug("eSCL probe unavailable, falling back to scanimage: %s", last_error)
        return None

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
        if dpi not in allowed_dpi(device) and dpi not in {200, 300, 600}:
            return ScanOutcome(ScanStatus.TRANSIENT, message=f"Unsupported DPI {dpi} for {device}")
        if work.exists():
            shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True, exist_ok=True)
        pages_expected = 2 if duplex else 1
        pattern = str(work / "page-%d.png")
        cmd = [
            "scanimage",
            "-d",
            device,
            f"--source={source_for(device, duplex)}",
            f"--resolution={dpi}",
            f"--mode={mode_for(device, mode)}",
            "--format=png",
            f"--batch={pattern}",
            "--batch-start=1",
            f"--batch-count={pages_expected}",
        ]
        result = self.runner.run(cmd, timeout=timeout, cancel_event=cancel_event)
        output = result.output
        files = _collect_pages(work)

        if result.cancelled:
            _cleanup_work(work)
            return ScanOutcome(ScanStatus.CANCELLED, message="Scan cancelled", returncode=result.returncode, stderr=output)

        if result.timed_out:
            _cleanup_work(work)
            log.error("scanimage timed out after %.1fs stderr=%s", timeout, output.strip())
            return ScanOutcome(
                ScanStatus.TIMEOUT,
                message=f"scanimage timed out after {timeout:.0f}s",
                returncode=result.returncode,
                stderr=output,
            )

        if files:
            try:
                for path in files:
                    validate_image(path)
            except ScanError as exc:
                _cleanup_work(work)
                log.error("Corrupt scan output: %s stderr=%s", exc, output.strip())
                return ScanOutcome(
                    ScanStatus.CORRUPT,
                    message=str(exc),
                    returncode=result.returncode,
                    stderr=output,
                )
            if looks_jam_or_cover(output):
                _cleanup_work(work)
                log.error("paper jam or cover open during scan stderr=%s", output.strip())
                return ScanOutcome(
                    ScanStatus.JAM,
                    message=_last_line(output) or "Paper jam or cover open",
                    returncode=result.returncode,
                    stderr=output,
                )
            if result.returncode != 0 and duplex and len(files) < pages_expected:
                _cleanup_work(work)
                log.error(
                    "Incomplete duplex scan rc=%s pages=%s stderr=%s",
                    result.returncode,
                    len(files),
                    output.strip(),
                )
                return ScanOutcome(
                    ScanStatus.TRANSIENT,
                    message="Duplex scan ended before both sides were captured",
                    returncode=result.returncode,
                    stderr=output,
                )
            return ScanOutcome(
                ScanStatus.SUCCESS,
                pages=files,
                returncode=result.returncode,
                stderr=output,
            )

        _cleanup_work(work)
        if feeder_empty(output) or result.returncode == 0:
            return ScanOutcome(ScanStatus.EMPTY, returncode=result.returncode, stderr=output)
        if result.returncode != 0 and not output.strip():
            # Some backends exit non-zero with no message when nothing is loaded.
            return ScanOutcome(ScanStatus.EMPTY, returncode=result.returncode, stderr=output)
        if looks_jam_or_cover(output):
            log.error("paper jam or cover open rc=%s stderr=%s", result.returncode, output.strip())
            return ScanOutcome(
                ScanStatus.JAM,
                message=_last_line(output) or "Paper jam or cover open",
                returncode=result.returncode,
                stderr=output,
            )
        if looks_busy(output):
            return ScanOutcome(
                ScanStatus.BUSY,
                message=_last_line(output) or "Scanner is busy",
                returncode=result.returncode,
                stderr=output,
            )
        if looks_io_fault(output) and "invalid argument" not in output.lower():
            log.error("transient device I/O rc=%s stderr=%s", result.returncode, output.strip())
            return ScanOutcome(
                ScanStatus.TRANSIENT,
                message=_last_line(output) or "Error during device I/O",
                returncode=result.returncode,
                stderr=output,
            )
        if looks_disconnected(output):
            return ScanOutcome(
                ScanStatus.DISCONNECTED,
                message=_last_line(output) or "Scanner disconnected",
                returncode=result.returncode,
                stderr=output,
            )
        log.error("scanimage failed rc=%s stderr=%s", result.returncode, output.strip())
        return ScanOutcome(
            ScanStatus.TRANSIENT,
            message=_last_line(output) or f"scanimage exited {result.returncode}",
            returncode=result.returncode,
            stderr=output,
        )


def _collect_pages(work: Path) -> list[Path]:
    files = sorted(work.glob("page-*.png"), key=natural_key)
    kept: list[Path] = []
    for path in files:
        try:
            if path.stat().st_size > 0:
                kept.append(path)
            else:
                path.unlink(missing_ok=True)
        except OSError:
            continue
    return kept


def _cleanup_work(work: Path) -> None:
    shutil.rmtree(work, ignore_errors=True)


def _last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""
