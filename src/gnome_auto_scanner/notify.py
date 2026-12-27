"""Desktop notifications over org.freedesktop.Notifications."""

from __future__ import annotations

import asyncio
import threading

from gnome_auto_scanner.logutil import get_logger

log = get_logger()

NOTIFY_NAME = "org.freedesktop.Notifications"
NOTIFY_PATH = "/org/freedesktop/Notifications"


async def send_notification_async(title: str, body: str, *, enabled: bool = True) -> None:
    if not enabled:
        return
    try:
        from dbus_next.aio import MessageBus

        bus = await MessageBus().connect()
        try:
            introspection = await bus.introspect(NOTIFY_NAME, NOTIFY_PATH)
            obj = bus.get_proxy_object(NOTIFY_NAME, NOTIFY_PATH, introspection)
            iface = obj.get_interface(NOTIFY_NAME)
            await iface.call_notify(
                "gnome-auto-scanner",
                0,
                "scanner",
                title,
                body,
                [],
                {},
                5000,
            )
        finally:
            bus.disconnect()
    except Exception as exc:
        log.info("notification: %s — %s (%s)", title, body, exc)


def send_notification(title: str, body: str, *, enabled: bool = True) -> None:
    if not enabled:
        return
    # Use a private event loop on a worker thread. Sharing the tray asyncio
    # loop with a second dbus-next MessageBus can stall StatusNotifier replies.
    thread = threading.Thread(
        target=_send_in_thread,
        args=(title, body),
        name="scanner-notify",
        daemon=True,
    )
    thread.start()


def _send_in_thread(title: str, body: str) -> None:
    try:
        asyncio.run(send_notification_async(title, body, enabled=True))
    except Exception as exc:
        log.info("notification: %s — %s (%s)", title, body, exc)
