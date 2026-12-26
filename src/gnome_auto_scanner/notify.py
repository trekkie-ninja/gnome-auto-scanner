"""Desktop notifications over org.freedesktop.Notifications."""

from __future__ import annotations

import asyncio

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
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        try:
            asyncio.run(send_notification_async(title, body, enabled=enabled))
        except Exception as exc:
            log.info("notification: %s — %s (%s)", title, body, exc)
        return
    loop.create_task(send_notification_async(title, body, enabled=enabled))
