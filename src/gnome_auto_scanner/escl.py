"""Lightweight eSCL ScannerStatus polling for local ipp-usb airscan devices."""

from __future__ import annotations

import errno
import http.client
import re
import subprocess
import xml.etree.ElementTree as ET
from urllib.parse import urlparse

from gnome_auto_scanner.logutil import get_logger

log = get_logger()

DEFAULT_IPP_USB_PORT = 60000
_STATUS_PATH = "/eSCL/ScannerStatus"
_PORT_RE = re.compile(r"(?:localhost|127\.0\.0\.1):(\d+)", re.IGNORECASE)
_MAX_REDIRECTS = 4


def is_airscan_usb(device: str, description: str = "") -> bool:
    """Return True for a local USB/eSCL airscan device."""
    if not device.startswith("airscan:"):
        return False
    blob = f"{device} {description}"
    return "(USB)" in blob or "127.0.0.1" in blob or "localhost" in blob.lower()


def discover_ipp_usb_ports(timeout: float = 2.0) -> list[int]:
    """Return candidate localhost ports, preferring `ipp-usb status` when present."""
    ports: list[int] = []
    try:
        proc = subprocess.run(
            ["ipp-usb", "status"],
            capture_output=True,
            text=True,
            timeout=max(0.2, timeout),
            check=False,
        )
        text = f"{proc.stdout or ''}\n{proc.stderr or ''}"
        for match in _PORT_RE.findall(text):
            port = int(match)
            if port not in ports:
                ports.append(port)
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass
    if DEFAULT_IPP_USB_PORT not in ports:
        ports.append(DEFAULT_IPP_USB_PORT)
    return ports


def fetch_scanner_status(port: int, timeout: float = 2.0) -> str:
    """GET ScannerStatus from local ipp-usb, following redirects."""
    host = "127.0.0.1"
    path = _STATUS_PATH
    for _ in range(_MAX_REDIRECTS + 1):
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        try:
            conn.request("GET", path, headers={"Accept": "text/xml, application/xml"})
            response = conn.getresponse()
            body = response.read()
            if response.status in {301, 302, 303, 307, 308}:
                location = response.getheader("Location") or ""
                parsed = urlparse(location)
                if parsed.hostname:
                    host = parsed.hostname
                if parsed.port:
                    port = parsed.port
                path = parsed.path or _STATUS_PATH
                if parsed.query:
                    path = f"{path}?{parsed.query}"
                continue
            if response.status != 200:
                raise EsclStatusError(f"ScannerStatus HTTP {response.status}")
            return body.decode("utf-8", errors="replace")
        finally:
            conn.close()
    raise EsclStatusError("ScannerStatus redirected too many times")


def parse_adf_state(xml_text: str) -> str | None:
    """Return the AdfState text, ignoring XML namespaces."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    for element in root.iter():
        if _local_name(element.tag) == "AdfState" and element.text:
            return element.text.strip()
    return None


def is_connection_refused(exc: BaseException) -> bool:
    if isinstance(exc, ConnectionRefusedError):
        return True
    if isinstance(exc, OSError) and exc.errno in {errno.ECONNREFUSED, errno.ECONNRESET}:
        return True
    reason = getattr(exc, "reason", None)
    if isinstance(reason, BaseException):
        return is_connection_refused(reason)
    return False


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class EsclStatusError(RuntimeError):
    """Raised when ScannerStatus cannot be read or parsed usefully."""
