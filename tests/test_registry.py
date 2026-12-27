from __future__ import annotations

from gnome_auto_scanner.backend import SaneBackend
from gnome_auto_scanner.registry import (
    AUTO_BACKEND,
    discover_backends,
    list_backend_names,
    select_backend,
)
from gnome_auto_scanner.sane import ScanError
from gnome_auto_scanner.simulate import SimulatedBackend


class FakeBackend:
    name = "fake"

    def __init__(self) -> None:
        self.ready = True

    def available(self) -> bool:
        return self.ready

    def list_devices(self, timeout, cancel_event=None):
        return [("fake:0", "Fake scanner")]

    def detect(self, explicit, timeout, cancel_event=None):
        return "fake:0", "Fake scanner"

    def scan_sheet(self, **kwargs):
        raise AssertionError("not used")


def test_builtin_backends_are_discoverable():
    names = list_backend_names()
    assert "sane" in names
    assert "simulate" in names
    factories = discover_backends()
    assert factories["sane"] is SaneBackend or factories["sane"].__name__ == "SaneBackend"
    backend = select_backend("simulate")
    assert isinstance(backend, SimulatedBackend)
    assert backend.name == "simulate"


def test_select_named_sane_backend():
    backend = select_backend("sane")
    assert isinstance(backend, SaneBackend)
    assert backend.name == "sane"


def test_auto_prefers_sane_when_available(monkeypatch):
    monkeypatch.setattr(SaneBackend, "available", lambda self: True)
    backend = select_backend(AUTO_BACKEND)
    assert backend.name == "sane"


def test_auto_can_choose_third_party_when_sane_unavailable():
    fake = FakeBackend

    class UnavailableSane(SaneBackend):
        def available(self) -> bool:
            return False

    backend = select_backend(
        "auto",
        factories={"sane": UnavailableSane, "fake": fake, "simulate": SimulatedBackend},
    )
    assert backend.name == "fake"


def test_unknown_backend_raises():
    try:
        select_backend("escl-native")
    except ScanError as exc:
        assert "Unknown scanner backend" in str(exc)
    else:
        raise AssertionError("expected ScanError")


def test_entry_point_can_register_third_party_backend(monkeypatch):
    class FakeEntry:
        name = "vendorcli"

        def load(self):
            return FakeBackend

    monkeypatch.setattr(
        "gnome_auto_scanner.registry._entry_points",
        lambda: [FakeEntry()],
    )
    names = list_backend_names()
    assert "vendorcli" in names
    backend = select_backend("vendorcli")
    assert backend.name == "fake" or backend.name == "vendorcli"
