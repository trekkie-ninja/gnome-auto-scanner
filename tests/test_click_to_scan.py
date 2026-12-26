from gnome_auto_scanner.backend import ScanOutcome, ScanStatus
from gnome_auto_scanner.engine import EngineState
from gnome_auto_scanner.sni import StatusNotifierItem
from tests.conftest import make_engine
from tests.fakes import ScriptedBackend


def test_item_is_menu_follows_click_to_scan():
    item = StatusNotifierItem(app_id="gnome-auto-scanner", title="Scanner", menu_path="/MenuBar")
    assert item.ItemIsMenu is True
    item.set_item_is_menu(False)
    assert item.ItemIsMenu is False
    item.set_item_is_menu(True)
    assert item.ItemIsMenu is True


def test_activate_callback_runs_on_left_click():
    item = StatusNotifierItem(app_id="gnome-auto-scanner", title="Scanner", menu_path="/MenuBar")
    called = {"count": 0}

    def on_activate() -> None:
        called["count"] += 1

    item.set_activate(on_activate)
    item.set_item_is_menu(False)
    item.Activate(0, 0)
    assert called["count"] == 1


def test_click_to_scan_wakes_loop_between_timer_ticks(config, clock, xdg, output_dir):
    backend = ScriptedBackend()
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.step()
    assert engine.snapshot().state == EngineState.WATCHING
    assert backend.scan_calls == 1

    engine._next_attempt = clock.now + 30
    backend.queue(ScanOutcome(ScanStatus.SUCCESS))
    assert engine.request_click_scan() == "requested"
    engine.step()
    assert engine.snapshot().session_count == 1
    assert list(output_dir.glob("scan_*.pdf"))


def test_click_to_scan_ignored_when_paused(config, clock, xdg):
    backend = ScriptedBackend()
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine.pause()
    assert engine.request_click_scan() == "paused"
    engine.step()
    assert backend.scan_calls == 0
    assert engine.snapshot().state == EngineState.PAUSED


def test_click_to_scan_ignored_when_already_scanning(config, clock, xdg):
    backend = ScriptedBackend()
    engine = make_engine(config, backend, clock, xdg / "cache")
    engine._state = EngineState.SCANNING
    assert engine.request_click_scan() == "busy"
    assert backend.scan_calls == 0


def test_click_to_scan_can_be_disabled_in_config(config):
    updated = config.normalized()
    updated.click_to_scan = False
    assert updated.normalized().click_to_scan is False
    item = StatusNotifierItem(app_id="gnome-auto-scanner", title="Scanner", menu_path="/MenuBar")
    item.set_item_is_menu(not updated.normalized().click_to_scan)
    assert item.ItemIsMenu is True
