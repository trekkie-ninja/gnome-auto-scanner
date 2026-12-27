from __future__ import annotations

import threading
import time
from pathlib import Path

from gnome_auto_scanner.backend import CommandResult, FeederState, SaneBackend, ScanStatus, SubprocessRunner
from gnome_auto_scanner.escl import parse_adf_state
from tests.conftest import write_page


class FakeRunner:
    def __init__(self, result: CommandResult, writer=None) -> None:
        self.result = result
        self.writer = writer
        self.calls: list[list[str]] = []

    def run(self, cmd, timeout, cancel_event=None):
        self.calls.append(cmd)
        if self.writer:
            self.writer(cmd)
        return self.result


def test_list_devices_parses_scanimage_output():
    runner = FakeRunner(
        CommandResult(
            0,
            "device `brother5:bus2;dev1' is a Brother DS-940DW USB scanner\n",
            "",
        )
    )
    backend = SaneBackend(runner)
    devices = backend.list_devices(timeout=5)
    assert devices[0][0].startswith("brother5:")
    device, desc = backend.detect(None, timeout=5)
    assert device.startswith("brother5:")
    assert "DS-940" in desc


def test_duplex_happy_path_uses_brother_source(tmp_path: Path):
    work = tmp_path / "sheet"

    def writer(cmd):
        work.mkdir(parents=True, exist_ok=True)
        write_page(work / "page-1.png")
        write_page(work / "page-2.png")

    runner = FakeRunner(CommandResult(0, "", "Scanning..."), writer=writer)
    backend = SaneBackend(runner)
    outcome = backend.scan_sheet(
        "brother5:bus2;dev1",
        duplex=True,
        dpi=300,
        mode="color",
        work=work,
        timeout=10,
    )
    assert outcome.status == ScanStatus.SUCCESS
    assert len(outcome.pages) == 2
    joined = " ".join(runner.calls[0])
    assert "--source=Automatic Document Feeder(left aligned,Duplex)" in joined
    assert "--mode=24bit Color[Fast]" in joined
    assert "--resolution=300" in joined


def test_simplex_happy_path(tmp_path: Path):
    work = tmp_path / "sheet"

    def writer(cmd):
        work.mkdir(parents=True, exist_ok=True)
        write_page(work / "page-1.png")

    runner = FakeRunner(CommandResult(0, "", ""), writer=writer)
    backend = SaneBackend(runner)
    outcome = backend.scan_sheet(
        "brother5:bus2;dev1",
        duplex=False,
        dpi=300,
        mode="gray",
        work=work,
        timeout=10,
    )
    assert outcome.status == ScanStatus.SUCCESS
    assert len(outcome.pages) == 1
    joined = " ".join(runner.calls[0])
    assert "--source=Automatic Document Feeder(left aligned)" in joined
    assert "--mode=True Gray" in joined


def test_feeder_empty_is_idle(tmp_path: Path):
    runner = FakeRunner(CommandResult(7, "", "scanimage: Document feeder out of documents"))
    backend = SaneBackend(runner)
    outcome = backend.scan_sheet(
        "brother5:bus2;dev1", True, 300, "color", tmp_path / "sheet", 10
    )
    assert outcome.status == ScanStatus.EMPTY


def test_jam_is_classified(tmp_path: Path):
    runner = FakeRunner(CommandResult(1, "", "scanimage: sane_start: Document jammed"))
    backend = SaneBackend(runner)
    outcome = backend.scan_sheet(
        "brother5:bus2;dev1", True, 300, "color", tmp_path / "sheet", 10
    )
    assert outcome.status == ScanStatus.JAM


def test_cover_open_is_classified(tmp_path: Path):
    runner = FakeRunner(CommandResult(1, "", "scanimage: Cover is open"))
    backend = SaneBackend(runner)
    outcome = backend.scan_sheet(
        "brother5:bus2;dev1", True, 300, "color", tmp_path / "sheet", 10
    )
    assert outcome.status == ScanStatus.JAM


def test_airscan_device_io_is_transient_not_jam(tmp_path: Path):
    runner = FakeRunner(
        CommandResult(
            1,
            "",
            "scanimage: open of device airscan:e1:Brother DS-940DWe (USB) failed: Error during device I/O",
        )
    )
    backend = SaneBackend(runner)
    outcome = backend.scan_sheet(
        "airscan:e1:Brother DS-940DWe (USB)", True, 300, "color", tmp_path / "sheet", 10
    )
    assert outcome.status == ScanStatus.TRANSIENT


def test_disconnect_is_classified(tmp_path: Path):
    runner = FakeRunner(CommandResult(1, "", "scanimage: open of device brother5: failed: Invalid argument"))
    backend = SaneBackend(runner)
    outcome = backend.scan_sheet(
        "brother5:bus2;dev1", True, 300, "color", tmp_path / "sheet", 10
    )
    assert outcome.status == ScanStatus.DISCONNECTED


def test_timeout_cleans_partial_pages(tmp_path: Path):
    work = tmp_path / "sheet"

    def writer(cmd):
        work.mkdir(parents=True, exist_ok=True)
        write_page(work / "page-1.png")

    runner = FakeRunner(CommandResult(-9, "", "", timed_out=True), writer=writer)
    backend = SaneBackend(runner)
    outcome = backend.scan_sheet("brother5:bus2;dev1", True, 300, "color", work, 1)
    assert outcome.status == ScanStatus.TIMEOUT
    assert not work.exists()


def test_corrupt_png_is_rejected(tmp_path: Path):
    work = tmp_path / "sheet"

    def writer(cmd):
        work.mkdir(parents=True, exist_ok=True)
        (work / "page-1.png").write_bytes(b"nope")

    runner = FakeRunner(CommandResult(0, "", ""), writer=writer)
    backend = SaneBackend(runner)
    outcome = backend.scan_sheet("brother5:bus2;dev1", False, 300, "color", work, 10)
    assert outcome.status == ScanStatus.CORRUPT
    assert not work.exists()


def test_incomplete_duplex_is_transient(tmp_path: Path):
    work = tmp_path / "sheet"

    def writer(cmd):
        work.mkdir(parents=True, exist_ok=True)
        write_page(work / "page-1.png")

    runner = FakeRunner(CommandResult(1, "", "Error during CMS conversion"), writer=writer)
    backend = SaneBackend(runner)
    outcome = backend.scan_sheet("brother5:bus2;dev1", True, 300, "color", work, 10)
    assert outcome.status == ScanStatus.TRANSIENT
    assert not work.exists()


def test_subprocess_runner_times_out_and_kills_hung_process():
    runner = SubprocessRunner()
    result = runner.run(["sleep", "30"], timeout=0.4)
    assert result.timed_out is True


def test_subprocess_runner_honours_cancel():
    runner = SubprocessRunner()
    cancel = threading.Event()
    cancel.set()
    result = runner.run(["sleep", "30"], timeout=5, cancel_event=cancel)
    assert result.cancelled is True


def test_cancel_active_reaps_process_and_later_calls_succeed():
    runner = SubprocessRunner()
    holder: dict[str, CommandResult] = {}

    def _run() -> None:
        holder["result"] = runner.run(["sleep", "30"], timeout=10)

    thread = threading.Thread(target=_run)
    thread.start()
    deadline = time.monotonic() + 2
    while runner._active is None and time.monotonic() < deadline:
        time.sleep(0.01)
    proc = runner._active
    assert proc is not None
    runner.cancel_active()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert holder["result"].cancelled is True
    assert proc.poll() is not None
    follow = runner.run(["sleep", "0.05"], timeout=2)
    assert follow.cancelled is False
    assert follow.timed_out is False
    assert follow.returncode == 0


class BlockingThenOkRunner:
    def __init__(self) -> None:
        self.started = threading.Event()
        self._cancel = threading.Event()
        self.calls = 0

    def cancel_active(self) -> None:
        self._cancel.set()

    def run(self, cmd, timeout, cancel_event=None):
        self.calls += 1
        if self.calls == 1:
            self.started.set()
            while not self._cancel.is_set() and not (cancel_event is not None and cancel_event.is_set()):
                time.sleep(0.01)
            return CommandResult(-15, "", "cancelled", cancelled=True)
        if cmd[:2] == ["scanimage", "-L"]:
            return CommandResult(
                0,
                "device `brother5:bus2;dev1' is a Brother DS-940DW USB scanner\n",
                "",
            )
        return CommandResult(0, "", "")


def test_backend_cancel_stops_inflight_call_and_later_calls_succeed(tmp_path: Path):
    runner = BlockingThenOkRunner()
    backend = SaneBackend(runner)
    holder: dict[str, object] = {}

    def _list() -> None:
        try:
            holder["error"] = None
            backend.list_devices(timeout=5)
        except Exception as exc:
            holder["error"] = exc

    thread = threading.Thread(target=_list)
    thread.start()
    assert runner.started.wait(timeout=2)
    backend.cancel()
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert holder["error"] is not None

    devices = backend.list_devices(timeout=5)
    assert devices[0][0].startswith("brother5:")

    work = tmp_path / "sheet"

    def writer_run(cmd, timeout, cancel_event=None):
        runner.calls += 1
        if cmd[:2] == ["scanimage", "-L"]:
            return CommandResult(
                0,
                "device `brother5:bus2;dev1' is a Brother DS-940DW USB scanner\n",
                "",
            )
        work.mkdir(parents=True, exist_ok=True)
        write_page(work / "page-1.png")
        write_page(work / "page-2.png")
        return CommandResult(0, "", "")

    runner.run = writer_run  # type: ignore[method-assign]
    outcome = backend.scan_sheet("brother5:bus2;dev1", True, 300, "color", work, 10)
    assert outcome.status == ScanStatus.SUCCESS


def test_backend_cancel_does_not_poison_later_calls(tmp_path: Path):
    runner = FakeRunner(
        CommandResult(
            0,
            "device `brother5:bus2;dev1' is a Brother DS-940DW USB scanner\n",
            "",
        )
    )
    backend = SaneBackend(runner)
    backend.cancel()
    devices = backend.list_devices(timeout=5)
    assert devices[0][0].startswith("brother5:")

    work = tmp_path / "sheet"

    def writer(cmd):
        work.mkdir(parents=True, exist_ok=True)
        write_page(work / "page-1.png")
        write_page(work / "page-2.png")

    runner.writer = writer
    outcome = backend.scan_sheet("brother5:bus2;dev1", True, 300, "color", work, 10)
    assert outcome.status == ScanStatus.SUCCESS


_STATUS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<scan:ScannerStatus xmlns:scan="http://schemas.hp.com/imaging/escl/2011/05/03"
                    xmlns:pwg="http://www.pwg.org/schemas/2010/12/sm">
  <pwg:State>Idle</pwg:State>
  <scan:AdfState>{adf}</scan:AdfState>
</scan:ScannerStatus>
"""


def test_parse_adf_state_ignores_namespaces():
    assert parse_adf_state(_STATUS_XML.format(adf="ScannerAdfEmpty")) == "ScannerAdfEmpty"
    assert parse_adf_state(_STATUS_XML.format(adf="ScannerAdfLoaded")) == "ScannerAdfLoaded"


def test_probe_feeder_empty_and_loaded_for_usb_airscan():
    backend = SaneBackend(
        FakeRunner(CommandResult(0, "", "")),
        status_fetcher=lambda port, timeout: _STATUS_XML.format(adf="ScannerAdfEmpty"),
        port_finder=lambda timeout: [60000],
    )
    device = "airscan:e1:Brother DS-940DWe (USB)"
    assert backend.probe_feeder(device) == FeederState.EMPTY

    backend._status_fetcher = lambda port, timeout: _STATUS_XML.format(adf="ScannerAdfLoaded")
    assert backend.probe_feeder(device) == FeederState.LOADED


def test_probe_feeder_connection_refused_is_disconnected():
    def refuse(port, timeout):
        raise ConnectionRefusedError("connection refused")

    backend = SaneBackend(
        FakeRunner(CommandResult(0, "", "")),
        status_fetcher=refuse,
        port_finder=lambda timeout: [60000],
    )
    assert backend.probe_feeder("airscan:e1:Brother DS-940DWe (USB)") == FeederState.DISCONNECTED


def test_probe_feeder_falls_back_for_non_usb_or_bad_status():
    backend = SaneBackend(
        FakeRunner(CommandResult(0, "", "")),
        status_fetcher=lambda port, timeout: "<not-xml",
        port_finder=lambda timeout: [60000],
    )
    assert backend.probe_feeder("brother5:bus2;dev1") is None
    assert backend.probe_feeder("airscan:e0:Office Scanner") is None
    assert backend.probe_feeder("airscan:e1:Brother DS-940DWe (USB)") is None
