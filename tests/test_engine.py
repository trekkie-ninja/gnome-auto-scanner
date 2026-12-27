from __future__ import annotations

import time
from pathlib import Path

from gnome_auto_scanner.backend import FeederState, ScanOutcome, ScanStatus
from gnome_auto_scanner.engine import EngineState
from tests.conftest import make_engine, write_page
from tests.fakes import HungBackend, ProbeBackend, ScriptedBackend


def _pdfs(output_dir: Path) -> list[Path]:
    return sorted(output_dir.glob("scan_*.pdf"))


def test_duplex_happy_path_writes_one_pdf(config, clock, xdg, output_dir):
    backend = ScriptedBackend()
    backend.queue(ScanOutcome(ScanStatus.SUCCESS))
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.step()
    assert engine.snapshot().session_count == 1
    assert engine.snapshot().state == EngineState.WATCHING
    files = _pdfs(output_dir)
    assert len(files) == 1
    assert files[0].stat().st_size > 0
    assert backend.last_scan_kwargs["duplex"] is True
    assert backend.last_scan_kwargs["dpi"] == 300
    assert backend.last_scan_kwargs["mode"] == "color"


def test_simplex_happy_path(config, clock, xdg, output_dir):
    config = config.normalized()
    engine_config = config
    backend = ScriptedBackend()
    backend.queue(ScanOutcome(ScanStatus.SUCCESS))
    engine = make_engine(engine_config, backend, clock, xdg / "cache")
    engine.update_config(duplex=False)
    engine.step()
    assert backend.last_scan_kwargs["duplex"] is False
    assert len(_pdfs(output_dir)) == 1


def test_feeder_empty_idle_polling(config, clock, xdg, output_dir):
    backend = ScriptedBackend()
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.step()
    status = engine.snapshot()
    assert status.state == EngineState.WATCHING
    assert status.last_error is None
    assert status.session_count == 0
    assert _pdfs(output_dir) == []
    engine.step()
    assert backend.scan_calls == 2
    assert engine.snapshot().state == EngineState.WATCHING


def test_jam_then_clear_auto_resumes(config, clock, xdg, output_dir):
    backend = ScriptedBackend()
    backend.queue(
        ScanOutcome(
            ScanStatus.JAM,
            message="Document jammed",
            returncode=1,
            stderr="scanimage: Document jammed",
        )
    )
    backend.queue(
        ScanOutcome(
            ScanStatus.DISCONNECTED,
            message="Invalid argument",
            returncode=1,
            stderr="scanimage: open of device brother5: failed: Invalid argument",
        )
    )
    backend.queue(ScanOutcome(ScanStatus.EMPTY, stderr="Document feeder out of documents"))
    backend.queue(ScanOutcome(ScanStatus.SUCCESS))
    engine = make_engine(config, backend, clock, xdg / "cache")

    engine.step()
    status = engine.snapshot()
    assert status.state == EngineState.JAM
    assert status.label == "Jam / Cover Open"
    assert status.retry_now_available is True
    assert _pdfs(output_dir) == []

    engine.step()
    assert engine.snapshot().state == EngineState.JAM
    assert _pdfs(output_dir) == []

    engine.step()
    assert engine.snapshot().state == EngineState.WATCHING
    assert engine.snapshot().last_error is None

    engine.step()
    assert engine.snapshot().session_count == 1
    assert engine.snapshot().state == EngineState.WATCHING
    assert len(_pdfs(output_dir)) == 1


def test_jam_retry_now_rescans_immediately(config, clock, xdg, output_dir):
    backend = ScriptedBackend()
    backend.queue(ScanOutcome(ScanStatus.JAM, message="Cover is open", stderr="Cover is open"))
    backend.queue(ScanOutcome(ScanStatus.SUCCESS))
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.step()
    assert engine.snapshot().state == EngineState.JAM
    engine.retry_now()
    engine.step()
    assert engine.snapshot().state == EngineState.WATCHING
    assert len(_pdfs(output_dir)) == 1


def test_disconnect_then_auto_reconnect(config, clock, xdg, output_dir):
    backend = ScriptedBackend()
    backend.connected = False
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.step()
    assert engine.snapshot().state == EngineState.WAITING
    backend.connected = True
    backend.queue(ScanOutcome(ScanStatus.SUCCESS))
    engine.step()
    assert engine.snapshot().state == EngineState.WATCHING
    assert engine.snapshot().session_count == 1
    assert len(_pdfs(output_dir)) == 1


def test_hung_scan_timeout_recovers(config, clock, xdg, output_dir):
    backend = ScriptedBackend()
    backend.queue(ScanOutcome(ScanStatus.TIMEOUT, message="scanimage timed out after 5s", stderr="hung"))
    backend.queue(ScanOutcome(ScanStatus.SUCCESS))
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.step()
    status = engine.snapshot()
    assert status.state == EngineState.ERROR
    assert status.retry_now_available is True
    assert _pdfs(output_dir) == []
    engine.retry_now()
    engine.step()
    assert engine.snapshot().session_count == 1
    assert len(_pdfs(output_dir)) == 1


def test_transient_error_backoff_and_recovery(config, clock, xdg, output_dir):
    backend = ScriptedBackend()
    backend.queue(
        ScanOutcome(
            ScanStatus.TRANSIENT,
            message="usb io error",
            returncode=1,
            stderr="Error during device I/O",
        )
    )
    backend.queue(ScanOutcome(ScanStatus.SUCCESS))
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.step()
    assert engine.snapshot().state == EngineState.ERROR
    assert engine.snapshot().last_error
    assert _pdfs(output_dir) == []
    engine.step()
    assert engine.snapshot().session_count == 1
    assert engine.snapshot().state == EngineState.WATCHING


def test_corrupt_partial_read_never_writes_pdf(config, clock, xdg, output_dir):
    backend = ScriptedBackend()
    backend.queue(ScanOutcome(ScanStatus.CORRUPT, message="corrupt image", stderr="bad png"))
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.step()
    assert engine.snapshot().state == EngineState.ERROR
    assert _pdfs(output_dir) == []
    leftovers = list(output_dir.glob("*"))
    assert leftovers == []


def test_combine_stack_finalize_and_discard(config, clock, xdg, output_dir):
    backend = ScriptedBackend()
    backend.queue(ScanOutcome(ScanStatus.SUCCESS))
    backend.queue(ScanOutcome(ScanStatus.SUCCESS))
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.update_config(combine=True)
    engine.step()
    engine.step()
    assert engine.snapshot().stack_pages == 4
    assert _pdfs(output_dir) == []
    engine.request_finalize_stack()
    engine.step()
    files = _pdfs(output_dir)
    assert len(files) == 1
    assert engine.snapshot().stack_pages == 0

    backend.queue(ScanOutcome(ScanStatus.SUCCESS))
    engine.step()
    assert engine.snapshot().stack_pages == 2
    engine.request_discard_stack()
    engine.step()
    assert engine.snapshot().stack_pages == 0
    assert len(_pdfs(output_dir)) == 1


def test_pause_and_scan_once(config, clock, xdg, output_dir):
    backend = ScriptedBackend()
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.pause()
    engine.step()
    assert engine.snapshot().state == EngineState.PAUSED
    assert backend.scan_calls == 0
    backend.queue(ScanOutcome(ScanStatus.SUCCESS))
    engine.scan_once()
    engine.step()
    assert engine.snapshot().session_count == 1
    assert engine.snapshot().state == EngineState.PAUSED
    assert len(_pdfs(output_dir)) == 1


def test_skip_blank_optional(config, clock, xdg, output_dir):
    backend = ScriptedBackend()

    def blank_success():
        work_pages = []
        return ScanOutcome(ScanStatus.SUCCESS, pages=work_pages)

    # ScriptedBackend fills non-blank pages when pages is empty. Queue a custom outcome
    # after writing blanks in a wrapper.
    original = backend.scan_sheet

    def scan_blank(**kwargs):
        work = kwargs["work"]
        work.mkdir(parents=True, exist_ok=True)
        pages = [write_page(work / "page-1.png", blank=True), write_page(work / "page-2.png", blank=True)]
        backend.scan_calls += 1
        backend.last_scan_kwargs = {
            "device": kwargs["device"],
            "duplex": kwargs["duplex"],
            "dpi": kwargs["dpi"],
            "mode": kwargs["mode"],
            "timeout": kwargs["timeout"],
        }
        return ScanOutcome(ScanStatus.SUCCESS, pages=pages)

    backend.scan_sheet = scan_blank  # type: ignore[method-assign]
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.update_config(skip_blank=True)
    engine.step()
    assert _pdfs(output_dir) == []
    assert engine.snapshot().session_count == 1
    del blank_success, original


def test_unexpected_backend_exception_does_not_crash(config, clock, xdg):
    backend = ScriptedBackend()
    backend.queue(RuntimeError("boom"))
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.step()
    assert engine.snapshot().state == EngineState.ERROR
    backend.queue(ScanOutcome(ScanStatus.EMPTY))
    engine.retry_now()
    engine.step()
    assert engine.snapshot().state == EngineState.WATCHING


def test_device_io_fault_retries_instead_of_sticking_in_jam(config, clock, xdg, output_dir):
    backend = ScriptedBackend()
    backend.device = "airscan:e1:Brother DS-940DWe (USB)"
    backend.description = "Brother DS-940DWe (USB)"
    backend.queue(
        ScanOutcome(
            ScanStatus.TRANSIENT,
            message="scanimage: open of device airscan:e1:Brother DS-940DWe (USB) failed: Error during device I/O",
            returncode=1,
            stderr="scanimage: open of device airscan:e1:Brother DS-940DWe (USB) failed: Error during device I/O",
        )
    )
    backend.queue(ScanOutcome(ScanStatus.SUCCESS))
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.step()
    assert engine.snapshot().state == EngineState.ERROR
    assert engine.snapshot().state != EngineState.JAM
    engine.retry_now()
    engine.step()
    assert engine.snapshot().state == EngineState.WATCHING
    assert engine.snapshot().session_count == 1
    assert list(output_dir.glob("scan_*.pdf"))


def _assert_recovers_after_cancel(engine, backend, output_dir):
    deadline = time.time() + 2
    while time.time() < deadline and engine.snapshot().session_count == 0:
        time.sleep(0.05)
    assert backend.cancel_calls >= 1
    assert engine.snapshot().session_count >= 1
    assert list(output_dir.glob("scan_*.pdf"))


def test_request_retry_cancels_inflight_scan_and_later_scans_succeed(config, clock, xdg, output_dir):
    backend = HungBackend()
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.start()
    assert backend.started.wait(timeout=2)
    backend.release_success = True
    engine.request_retry()
    assert backend.cancelled.wait(timeout=2)
    _assert_recovers_after_cancel(engine, backend, output_dir)
    engine.stop()


def test_request_reconnect_cancels_inflight_scan_and_later_scans_succeed(config, clock, xdg, output_dir):
    backend = HungBackend()
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.start()
    assert backend.started.wait(timeout=2)
    backend.release_success = True
    engine.request_reconnect()
    assert backend.cancelled.wait(timeout=2)
    _assert_recovers_after_cancel(engine, backend, output_dir)
    engine.stop()


def test_pause_and_resume_cancel_inflight_scan_and_later_scans_succeed(config, clock, xdg, output_dir):
    backend = HungBackend()
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.start()
    assert backend.started.wait(timeout=2)
    engine.pause()
    assert backend.cancelled.wait(timeout=2)
    backend.release_success = True
    engine.resume()
    _assert_recovers_after_cancel(engine, backend, output_dir)
    engine.stop()


def test_reconnect_cancels_hung_scan_and_resumes(config, clock, xdg, output_dir):
    backend = HungBackend()
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.start()
    assert backend.started.wait(timeout=2)
    backend.release_success = True
    engine.reconnect()
    assert backend.cancelled.wait(timeout=2)
    deadline = __import__("time").time() + 2
    while __import__("time").time() < deadline and engine.snapshot().session_count == 0:
        __import__("time").sleep(0.05)
    engine.stop()
    assert backend.cancel_calls >= 1
    assert engine.snapshot().session_count >= 1
    assert list(output_dir.glob("scan_*.pdf"))


def test_detect_is_cached_across_empty_polls(config, clock, xdg):
    backend = ScriptedBackend()
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.step()
    engine.step()
    engine.step()
    assert backend.detect_calls == 1
    assert backend.scan_calls == 3
    assert engine.snapshot().device == backend.device


def test_detect_runs_again_after_disconnect_and_reconnect(config, clock, xdg):
    backend = ScriptedBackend()
    backend.queue(ScanOutcome(ScanStatus.DISCONNECTED, message="Scanner disconnected"))
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.step()
    assert engine.snapshot().state == EngineState.WAITING
    assert engine.snapshot().device is None
    assert backend.detect_calls == 1

    backend.queue(ScanOutcome(ScanStatus.EMPTY))
    engine.step()
    assert backend.detect_calls == 2
    assert engine.snapshot().state == EngineState.WATCHING

    engine.request_reconnect()
    engine.step()
    assert backend.detect_calls == 3


def test_escl_empty_feeder_stays_watching_without_scanning(config, clock, xdg):
    backend = ProbeBackend()
    backend.feeder = FeederState.EMPTY
    engine = make_engine(config, backend, clock, xdg / "cache")
    seen: list[EngineState] = []
    engine.add_listener(lambda status: seen.append(status.state))
    engine.step()
    engine.step()
    assert backend.probe_calls == 2
    assert backend.scan_calls == 0
    assert backend.detect_calls == 1
    assert engine.snapshot().state == EngineState.WATCHING
    assert EngineState.SCANNING not in seen


def test_escl_loaded_feeder_starts_scan(config, clock, xdg, output_dir):
    backend = ProbeBackend()
    backend.feeder = FeederState.LOADED
    backend.queue(ScanOutcome(ScanStatus.SUCCESS))
    engine = make_engine(config, backend, clock, xdg / "cache")
    seen: list[EngineState] = []
    engine.add_listener(lambda status: seen.append(status.state))
    engine.step()
    assert backend.scan_calls == 1
    assert engine.snapshot().session_count == 1
    assert EngineState.SCANNING in seen
    assert list(output_dir.glob("scan_*.pdf"))


def test_escl_connection_refused_enters_waiting(config, clock, xdg):
    backend = ProbeBackend()
    backend.feeder = FeederState.DISCONNECTED
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.step()
    assert engine.snapshot().state == EngineState.WAITING
    assert engine.snapshot().device is None
    assert backend.scan_calls == 0


def test_missing_probe_feeder_falls_back_to_scan_sheet(config, clock, xdg):
    backend = ScriptedBackend()
    engine = make_engine(config, backend, clock, xdg / "cache")
    seen: list[EngineState] = []
    engine.add_listener(lambda status: seen.append(status.state))
    engine.step()
    assert backend.scan_calls == 1
    assert engine.snapshot().state == EngineState.WATCHING
    assert EngineState.SCANNING not in seen


def test_reconnect_click_retries_immediately(config, clock, xdg):
    backend = ScriptedBackend()
    backend.connected = False
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.step()
    assert engine.snapshot().state == EngineState.WAITING
    backend.connected = True
    engine.reconnect()
    engine.step()
    assert engine.snapshot().scanner_name == "Brother DS-940DW"
