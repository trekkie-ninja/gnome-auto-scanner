"""Discover the Brother DS-940DWe, preferring brother5 over airscan."""

from __future__ import annotations

import re
from collections.abc import Callable

from gnome_auto_scanner.sane import ScanError, is_ds940

DEVICE_LINE = re.compile(r"device `([^`]+)' is a (.+)$")

ListDevicesFn = Callable[[], list[tuple[str, str]]]


def parse_device_list(text: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for line in text.splitlines():
        match = DEVICE_LINE.search(line.strip())
        if match:
            found.append((match.group(1), match.group(2)))
    return found


def choose_device(
    devices: list[tuple[str, str]],
    explicit: str | None = None,
) -> tuple[str, str]:
    if explicit:
        for device, desc in devices:
            if device == explicit:
                return device, desc
        raise ScanError(f"Configured scanner {explicit} is not currently available.")

    brother = [item for item in devices if item[0].startswith("brother5:") and is_ds940(*item)]
    airscan = [item for item in devices if item[0].startswith("airscan:") and is_ds940(*item)]
    if brother:
        return brother[0]
    if airscan:
        return airscan[0]
    any_ds = [item for item in devices if is_ds940(*item)]
    if any_ds:
        return any_ds[0]
    raise ScanError(
        "Brother DS-940DWe not found. Power it on and check `scanimage -L`."
    )


def detect_device(
    devices: list[tuple[str, str]],
    explicit: str | None = None,
) -> tuple[str, str]:
    return choose_device(devices, explicit or None)
