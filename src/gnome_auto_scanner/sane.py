"""Brother DS-940DWe SANE backend names, sources, and mode mappings."""

from __future__ import annotations

BROTHER_DUPLEX = "Automatic Document Feeder(left aligned,Duplex)"
BROTHER_SIMPLEX = "Automatic Document Feeder(left aligned)"
AIRSCAN_DUPLEX = "ADF Duplex"
AIRSCAN_SIMPLEX = "ADF"

EMPTY_PATTERNS = (
    "out of documents",
    "no documents",
    "document feeder empty",
    "feeder is empty",
    "adf empty",
    "no paper",
)

DISCONNECT_PATTERNS = (
    "failed to open device",
    "no such device",
    "invalid argument",
    "device not found",
    "error during device i/o",
    "i/o error",
    "usb",
    "not available",
    "offline",
    "unplugged",
    "connection refused",
    "could not open",
)

JAM_PATTERNS = (
    "document jammed",
    "paper jam",
    "paper jammed",
    "jammed",
    "adf jam",
    "feeder jam",
)

COVER_PATTERNS = (
    "cover is open",
    "cover open",
    "adf cover open",
    "cover opened",
    "lid open",
)

IO_FAULT_PATTERNS = (
    "invalid argument",
    "error during device i/o",
    "i/o error",
)

BUSY_PATTERNS = (
    "device busy",
    "busy",
    "resource busy",
)


class ScanError(RuntimeError):
    """Raised when a scan or device operation fails."""


def backend_of(device: str) -> str:
    if device.startswith("brother5:"):
        return "brother5"
    if device.startswith("airscan:"):
        return "airscan"
    return "other"


def source_for(device: str, duplex: bool) -> str:
    kind = backend_of(device)
    if kind == "airscan":
        return AIRSCAN_DUPLEX if duplex else AIRSCAN_SIMPLEX
    return BROTHER_DUPLEX if duplex else BROTHER_SIMPLEX


def mode_for(device: str, mode: str) -> str:
    key = mode.strip().lower()
    kind = backend_of(device)
    if kind == "airscan":
        mapping = {
            "color": "Color",
            "gray": "Gray",
            "grey": "Gray",
            "grayscale": "Gray",
        }
        if key in ("bw", "black", "black & white", "lineart"):
            raise ScanError(
                "The airscan backend for this scanner supports Color or Gray, not Black & White."
            )
        return mapping.get(key, mode)
    mapping = {
        "color": "24bit Color[Fast]",
        "gray": "True Gray",
        "grey": "True Gray",
        "grayscale": "True Gray",
        "bw": "Black & White",
        "black": "Black & White",
        "black & white": "Black & White",
        "lineart": "Black & White",
    }
    return mapping.get(key, mode)


def allowed_dpi(device: str) -> set[int]:
    if backend_of(device) == "airscan":
        return {100, 150, 200, 300, 400, 600}
    return {100, 150, 200, 300, 400, 600, 1200}


def feeder_empty(text: str) -> bool:
    low = text.lower()
    return any(pattern in low for pattern in EMPTY_PATTERNS)


def looks_disconnected(text: str) -> bool:
    low = text.lower()
    return any(pattern in low for pattern in DISCONNECT_PATTERNS)


def looks_busy(text: str) -> bool:
    low = text.lower()
    return any(pattern in low for pattern in BUSY_PATTERNS)


def looks_jam_or_cover(text: str) -> bool:
    low = text.lower()
    return any(pattern in low for pattern in JAM_PATTERNS) or any(
        pattern in low for pattern in COVER_PATTERNS
    )


def looks_io_fault(text: str) -> bool:
    low = text.lower()
    return any(pattern in low for pattern in IO_FAULT_PATTERNS)


def is_ds940(device: str, desc: str) -> bool:
    blob = f"{device} {desc}".lower()
    return "ds-940" in blob or "ds940" in blob
