from gnome_auto_scanner.engine import EngineState, EngineStatus
from gnome_auto_scanner.icons import TrayIconName
from gnome_auto_scanner.tray_state import TrayIconController


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _status(state: EngineState, last_saved: str | None = None, session_count: int = 0) -> EngineStatus:
    return EngineStatus(
        state=state,
        scanner_name="Brother",
        device="brother5:0",
        session_count=session_count,
        last_saved=last_saved,
        last_error=None,
        paused=state == EngineState.PAUSED,
        combine=False,
        stack_pages=0,
        notifications=True,
        duplex=True,
        dpi=300,
        mode="color",
        skip_blank=False,
        retry_now_available=False,
    )


def test_engine_states_map_to_style1_icons():
    controller = TrayIconController(clock=FakeClock())
    assert controller.update(_status(EngineState.WATCHING)) == TrayIconName.READY
    assert controller.update(_status(EngineState.SCANNING)) == TrayIconName.SCANNING
    assert controller.update(_status(EngineState.PAUSED)) == TrayIconName.PAUSED
    assert controller.update(_status(EngineState.WAITING)) == TrayIconName.OFFLINE
    assert controller.update(_status(EngineState.ERROR)) == TrayIconName.ERROR
    assert controller.update(_status(EngineState.JAM)) == TrayIconName.ERROR


def test_saved_flash_then_returns_to_ready():
    clock = FakeClock()
    controller = TrayIconController(flash_seconds=2.5, clock=clock)
    controller.update(_status(EngineState.WATCHING))
    icon = controller.update(_status(EngineState.WATCHING, last_saved="/tmp/scan.pdf", session_count=1))
    assert icon == TrayIconName.SAVED
    clock.now = 2.4
    assert controller.update(_status(EngineState.WATCHING, last_saved="/tmp/scan.pdf", session_count=1)) == TrayIconName.SAVED
    clock.now = 2.6
    assert controller.update(_status(EngineState.WATCHING, last_saved="/tmp/scan.pdf", session_count=1)) == TrayIconName.READY


def test_saved_flash_cancelled_by_pause_offline_and_error():
    for state in (EngineState.PAUSED, EngineState.WAITING, EngineState.ERROR, EngineState.JAM):
        clock = FakeClock()
        controller = TrayIconController(flash_seconds=2.5, clock=clock)
        controller.update(_status(EngineState.WATCHING))
        controller.update(_status(EngineState.WATCHING, last_saved="/tmp/scan.pdf", session_count=1))
        assert controller.current == TrayIconName.SAVED
        icon = controller.update(_status(state, last_saved="/tmp/scan.pdf", session_count=1))
        assert icon != TrayIconName.SAVED
        assert controller.flash_remaining() == 0.0


def test_saved_flash_starts_after_save_recorded_during_scanning():
    clock = FakeClock()
    controller = TrayIconController(flash_seconds=2.5, clock=clock)
    controller.update(_status(EngineState.SCANNING))
    assert controller.update(_status(EngineState.SCANNING, last_saved="/tmp/scan.pdf", session_count=1)) == TrayIconName.SCANNING
    assert controller.update(_status(EngineState.WATCHING, last_saved="/tmp/scan.pdf", session_count=1)) == TrayIconName.SAVED


def test_saved_flash_yields_to_scanning_then_resumes_if_poll_is_empty():
    clock = FakeClock()
    controller = TrayIconController(flash_seconds=2.5, clock=clock)
    controller.update(_status(EngineState.WATCHING))
    controller.update(_status(EngineState.WATCHING, last_saved="/tmp/scan.pdf", session_count=1))
    assert controller.update(_status(EngineState.SCANNING, last_saved="/tmp/scan.pdf", session_count=1)) == TrayIconName.SCANNING
    clock.now = 1.0
    assert controller.update(_status(EngineState.WATCHING, last_saved="/tmp/scan.pdf", session_count=1)) == TrayIconName.SAVED
    clock.now = 2.6
    assert controller.update(_status(EngineState.WATCHING, last_saved="/tmp/scan.pdf", session_count=1)) == TrayIconName.READY
