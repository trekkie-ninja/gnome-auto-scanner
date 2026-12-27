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
        self._active: subprocess.Popen | None = None

    def cancel_active(self) -> None:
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
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
            self._active = proc
        except FileNotFoundError as exc:
            raise ScanError(f"{cmd[0]} is not installed or not on PATH") from exc
        except OSError as exc:
            raise ScanError(f"Failed to start {cmd[0]}: {exc}") from exc

        deadline = time.monotonic() + max(0.1, timeout)
        stdout = ""
        stderr = ""
        while True:
            if cancel_event is not None and cancel_event.is_set():
                self._stop_group(proc)
                stdout, stderr = self._drain(proc)
                return CommandResult(proc.returncode or -signal.SIGTERM, stdout, stderr, cancelled=True)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._stop_group(proc)
                stdout, stderr = self._drain(proc)
                return CommandResult(proc.returncode or -signal.SIGKILL, stdout, stderr, timed_out=True)
            try:
                stdout, stderr = proc.communicate(timeout=min(0.2, remaining))
                return CommandResult(proc.returncode or 0, stdout or "", stderr or "")
            except subprocess.TimeoutExpired:
                continue
            finally:
                if proc.poll() is not None and self._active is proc:
                    self._active = None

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


class SaneBackend:
    """SANE/`scanimage` backend, including Brother DS-940DWe brother5/airscan support."""

    name = "sane"

    def __init__(self, runner: CommandRunner | None = None) -> None:
        self.runner = runner or SubprocessRunner()
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()
        cancel = getattr(self.runner, "cancel_active", None)
        if callable(cancel):
            cancel()

    def available(self) -> bool:
        from shutil import which

        return which("scanimage") is not None

    def _merged_cancel(self, cancel_event: threading.Event | None) -> threading.Event:
        if cancel_event is None:
            return self._cancel
        if self._cancel.is_set():
            cancel_event.set()
        return cancel_event

    def list_devices(
        self,
        timeout: float,
        cancel_event: threading.Event | None = None,
    ) -> list[tuple[str, str]]:
        result = self.runner.run(
            ["scanimage", "-L"],
            timeout=timeout,
            cancel_event=self._merged_cancel(cancel_event),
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
        return detect_device(devices, explicit)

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
        result = self.runner.run(cmd, timeout=timeout, cancel_event=self._merged_cancel(cancel_event))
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
