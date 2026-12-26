from gnome_auto_scanner.devices import choose_device, parse_device_list
from gnome_auto_scanner.sane import (
    ScanError,
    feeder_empty,
    looks_io_fault,
    looks_jam_or_cover,
    mode_for,
    source_for,
)


def test_prefers_brother5_over_airscan():
    devices = [
        ("airscan:e0:Brother DS-940DW", "Brother DS-940DW"),
        ("brother5:bus2;dev1", "Brother DS-940DW USB scanner"),
    ]
    device, desc = choose_device(devices)
    assert device.startswith("brother5:")
    assert "DS-940" in desc


def test_parse_scanimage_list():
    text = "device `brother5:bus2;dev1' is a Brother DS-940DW USB scanner\n"
    assert parse_device_list(text) == [("brother5:bus2;dev1", "Brother DS-940DW USB scanner")]


def test_brother_source_and_mode_strings():
    device = "brother5:bus2;dev1"
    assert source_for(device, True) == "Automatic Document Feeder(left aligned,Duplex)"
    assert source_for(device, False) == "Automatic Document Feeder(left aligned)"
    assert mode_for(device, "color") == "24bit Color[Fast]"
    assert mode_for(device, "gray") == "True Gray"


def test_airscan_source_and_mode_strings():
    device = "airscan:wsd:Brother"
    assert source_for(device, True) == "ADF Duplex"
    assert source_for(device, False) == "ADF"
    assert mode_for(device, "color") == "Color"
    assert mode_for(device, "gray") == "Gray"


def test_feeder_empty_patterns():
    assert feeder_empty("scanimage: sane_start: Document feeder out of documents")
    assert feeder_empty("No documents in ADF")
    assert not feeder_empty("Error during device I/O")


def test_jam_and_cover_patterns():
    assert looks_jam_or_cover("scanimage: Document jammed")
    assert looks_jam_or_cover("paper jam in ADF")
    assert looks_jam_or_cover("Cover is open")
    assert looks_jam_or_cover("cover open")
    assert not looks_jam_or_cover("Document feeder out of documents")
    assert looks_io_fault("Invalid argument")
    assert looks_io_fault("Error during device I/O")


def test_airscan_rejects_lineart():
    try:
        mode_for("airscan:foo", "bw")
    except ScanError as exc:
        assert "Color or Gray" in str(exc)
    else:
        raise AssertionError("expected ScanError")
