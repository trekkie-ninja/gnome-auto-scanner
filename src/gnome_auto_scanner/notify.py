"""Desktop notifications that stay quiet during normal empty-feeder polling."""

from __future__ import annotations

import shutil
import subprocess

from gnome_auto_scanner.logutil import get_logger

log = get_logger()


def send_notification(title: str, body: str, *, enabled: bool = True) -> None:
    if not enabled:
        return
    notify = shutil.which("notify-send")
    if not notify:
        log.info("notification: %s — %s", title, body)
        return
    try:
        subprocess.Popen(
            [notify, "--app-name=gnome-auto-scanner", title, body],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        log.warning("failed to send notification: %s", exc)
