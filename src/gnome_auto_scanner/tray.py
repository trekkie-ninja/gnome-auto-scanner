"""GNOME StatusNotifier / AppIndicator tray UI over session D-Bus."""

from __future__ import annotations

import asyncio
import os
import signal
import subprocess
from pathlib import Path

from dbus_next.aio import MessageBus
from dbus_next.constants import BusType

from gnome_auto_scanner.dbus_hardening import harden_dbus_next_writer
from gnome_auto_scanner.dbusmenu import MENU_OBJECT_PATH, DBusMenu, MenuItem
from gnome_auto_scanner.engine import EngineState, EngineStatus, ScanEngine
from gnome_auto_scanner.icons import TrayIconName, ensure_icons, icon_pixmaps
from gnome_auto_scanner.tray_state import TrayIconController
from gnome_auto_scanner.logutil import get_logger
from gnome_auto_scanner.notify import send_notification
from gnome_auto_scanner.paths import log_file
from gnome_auto_scanner.preferences import PreferencesServer
from gnome_auto_scanner.registry import select_backend
from gnome_auto_scanner.sni import (
    SNI_OBJECT_PATH,
    WATCHER_NAME,
    StatusNotifierItem,
    register_with_watcher,
)

log = get_logger()

APP_ID = "gnome-auto-scanner"


class TrayApp:
    def __init__(self, engine: ScanEngine, config_path: Path | None = None) -> None:
        self.engine = engine
        self.config_path = config_path
        self.prefs: PreferencesServer | None = None
        self.icons = ensure_icons()
        self.pixmaps = {state: icon_pixmaps(state) for state in TrayIconName}
        self.icon_controller = TrayIconController()
        self._flash_handle: asyncio.Handle | None = None
        self.item = StatusNotifierItem(app_id=APP_ID, title="GNOME Auto Scanner", menu_path=MENU_OBJECT_PATH)
        self.menu = DBusMenu()
        self.bus: MessageBus | None = None
        self.service_name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        self._stop = asyncio.Event()
        self._last_saved: str | None = None
        self._last_state: EngineState | None = None
        self._last_error: str | None = None
        self._last_icon_state: TrayIconName | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        engine.add_listener(self._on_status)
        self.item.set_activate(self._on_activate)
        self.item.set_item_is_menu(not engine.config.click_to_scan)

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        harden_dbus_next_writer()
        self.bus = await MessageBus(bus_type=BusType.SESSION).connect()
        self.bus.export(SNI_OBJECT_PATH, self.item)
        self.bus.export(MENU_OBJECT_PATH, self.menu)
        await self.bus.request_name(self.service_name)
        await self._register()
        await self._watch_watcher()
        self._apply_status(self.engine.snapshot())
        self.prefs = PreferencesServer(
            get_config=lambda: self.engine.config,
            on_save=self._on_preferences_saved,
            config_path=self.config_path or self.engine.config_path,
        )
        self.prefs.start()
        refresh = asyncio.create_task(self._refresh_loop())
        try:
            await self._stop.wait()
        finally:
            refresh.cancel()
            if self.prefs is not None:
                self.prefs.stop()
            self.engine.stop()
            if self.bus is not None:
                self.bus.disconnect()

    def request_stop(self) -> None:
        self._stop.set()

    async def _register(self) -> None:
        assert self.bus is not None
        try:
            await register_with_watcher(self.bus, self.service_name)
            log.info("registered tray icon with StatusNotifierWatcher")
        except Exception as exc:
            log.warning("StatusNotifierWatcher unavailable (%s); icon will appear when the host starts", exc)

    async def _watch_watcher(self) -> None:
        assert self.bus is not None
        introspection = await self.bus.introspect("org.freedesktop.DBus", "/org/freedesktop/DBus")
        proxy = self.bus.get_proxy_object("org.freedesktop.DBus", "/org/freedesktop/DBus", introspection)
        dbus = proxy.get_interface("org.freedesktop.DBus")

        def _owner_changed(name: str, old: str, new: str) -> None:
            if name == WATCHER_NAME and new:
                asyncio.create_task(self._register())

        dbus.on_name_owner_changed(_owner_changed)

    async def _refresh_loop(self) -> None:
        while not self._stop.is_set():
            self._apply_status(self.engine.snapshot())
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=0.75)
            except TimeoutError:
                continue

    def _on_status(self, status: EngineStatus) -> None:
        loop = self._loop
        if loop is None:
            self._apply_status(status)
            return
        loop.call_soon_threadsafe(self._apply_status, status)

    def _apply_status(self, status: EngineStatus) -> None:
        try:
            self._apply_status_unsafe(status)
        except Exception:
            log.exception("failed to update tray status")

    def _apply_status_unsafe(self, status: EngineStatus) -> None:
        icon_state = self.icon_controller.update(status)
        if icon_state != self._last_icon_state:
            self.item.set_icon(
                name="",
                theme_path="",
                pixmap=self.pixmaps[icon_state],
            )
            self.item.set_title(f"Scanner: {status.label}")
            self.item.set_tooltip(f"Scanner: {status.label}", status.scanner_name or "")
            self._last_icon_state = icon_state
        self._schedule_flash_end()
        self._maybe_notify(status)
        self.item.set_item_is_menu(not self.engine.config.click_to_scan)
        self.menu.replace_items(self._menu_items(status))
        self._last_saved = status.last_saved
        self._last_state = status.state
        self._last_error = status.last_error

    def _schedule_flash_end(self) -> None:
        remaining = self.icon_controller.flash_remaining()
        if self._flash_handle is not None:
            self._flash_handle.cancel()
            self._flash_handle = None
        if remaining <= 0 or self._loop is None:
            return
        self._flash_handle = self._loop.call_later(remaining, self._end_saved_flash)

    def _end_saved_flash(self) -> None:
        self._flash_handle = None
        self._apply_status(self.engine.snapshot())

    def _maybe_notify(self, status: EngineStatus) -> None:
        if not status.notifications:
            return
        if status.last_saved and status.last_saved != self._last_saved and self._last_saved is not None:
            send_notification("Scan saved", Path(status.last_saved).name, enabled=True)
        elif status.last_saved and self._last_saved is None and status.session_count > 0:
            send_notification("Scan saved", Path(status.last_saved).name, enabled=True)
        if status.state == EngineState.WAITING and self._last_state != EngineState.WAITING:
            send_notification("Waiting for scanner", status.last_error or "Scanner disconnected or sleeping")
        if status.state == EngineState.JAM and self._last_state != EngineState.JAM:
            send_notification(
                "Jam / Cover Open",
                status.last_error or "Clear the paper jam or close the scanner cover",
            )
        if status.state == EngineState.ERROR and status.last_error and status.last_error != self._last_error:
            send_notification("Scanner error", status.last_error)
        if (
            self._last_state == EngineState.WAITING
            and status.state in (EngineState.WATCHING, EngineState.SCANNING, EngineState.PAUSED)
        ):
            send_notification("Scanner reconnected", status.scanner_name or "DS-940DWe is available again")
        if (
            self._last_state == EngineState.JAM
            and status.state in (EngineState.WATCHING, EngineState.SCANNING, EngineState.PAUSED)
        ):
            send_notification("Scanner ready", "Jam or cover-open error cleared; watching resumed")

    def _menu_items(self, status: EngineStatus) -> list[MenuItem]:
        scanner = status.scanner_name or "not detected"
        last = Path(status.last_saved).name if status.last_saved else "none"
        items = [
            MenuItem(
                1,
                f"{status.label}  ·  {scanner}  ·  {status.session_count} scan(s)  ·  last: {last}",
                enabled=False,
            )
        ]
        if status.last_error and status.state in (EngineState.ERROR, EngineState.WAITING, EngineState.JAM):
            items.append(MenuItem(2, f"Last error: {status.last_error}", enabled=False))
        if status.combine or status.stack_pages:
            items.append(MenuItem(3, f"Combine stack: {status.stack_pages} page(s) held", enabled=False))
        items.append(MenuItem(4, type="separator"))
        items.append(
            MenuItem(
                5,
                "Resume Watching" if status.paused else "Pause Watching",
                on_clicked=self._toggle_pause,
            )
        )
        items.append(MenuItem(6, "Scan Once", on_clicked=self.engine.scan_once))
        items.append(
            MenuItem(7, "Retry Now", visible=status.retry_now_available, on_clicked=self.engine.retry_now)
        )
        items.append(MenuItem(8, type="separator"))
        items.append(
            MenuItem(
                9,
                "Duplex (two-sided)",
                toggle_type="radio",
                toggle_state=1 if status.duplex else 0,
                on_clicked=lambda: self.engine.update_config(duplex=True),
            )
        )
        items.append(
            MenuItem(
                10,
                "Simplex (one-sided)",
                toggle_type="radio",
                toggle_state=0 if status.duplex else 1,
                on_clicked=lambda: self.engine.update_config(duplex=False),
            )
        )
        items.append(
            MenuItem(
                11,
                "Skip blank pages",
                toggle_type="checkmark",
                toggle_state=1 if status.skip_blank else 0,
                on_clicked=lambda: self.engine.update_config(skip_blank=not self.engine.snapshot().skip_blank),
            )
        )
        items.append(
            MenuItem(
                12,
                "Combine stack into one PDF",
                toggle_type="checkmark",
                toggle_state=1 if status.combine else 0,
                on_clicked=lambda: self.engine.update_config(combine=not self.engine.snapshot().combine),
            )
        )
        show_stack = status.combine or status.stack_pages > 0
        items.append(
            MenuItem(
                13,
                "Finalize Combined PDF",
                enabled=status.stack_pages > 0,
                visible=show_stack,
                on_clicked=self.engine.request_finalize_stack,
            )
        )
        items.append(
            MenuItem(
                14,
                "Discard Stack",
                enabled=status.stack_pages > 0,
                visible=show_stack,
                on_clicked=self.engine.request_discard_stack,
            )
        )
        items.append(
            MenuItem(
                15,
                "Color",
                toggle_type="radio",
                toggle_state=1 if status.mode != "gray" else 0,
                on_clicked=lambda: self.engine.update_config(mode="color"),
            )
        )
        items.append(
            MenuItem(
                16,
                "Gray",
                toggle_type="radio",
                toggle_state=1 if status.mode == "gray" else 0,
                on_clicked=lambda: self.engine.update_config(mode="gray"),
            )
        )
        for offset, dpi in enumerate((200, 300, 600)):
            items.append(
                MenuItem(
                    17 + offset,
                    f"{dpi} DPI",
                    toggle_type="radio",
                    toggle_state=1 if status.dpi == dpi else 0,
                    on_clicked=lambda value=dpi: self.engine.update_config(dpi=value),
                )
            )
        items.append(MenuItem(20, type="separator"))
        items.append(MenuItem(21, "Open Scans Folder", on_clicked=self._open_scans))
        items.append(MenuItem(22, "Reconnect / Rescan Devices", on_clicked=self.engine.reconnect))
        items.append(MenuItem(23, "View Log", on_clicked=self._open_log))
        items.append(
            MenuItem(
                24,
                "Desktop notifications",
                toggle_type="checkmark",
                toggle_state=1 if status.notifications else 0,
                on_clicked=lambda: self.engine.update_config(
                    notifications=not self.engine.snapshot().notifications
                ),
            )
        )
        items.append(MenuItem(25, type="separator"))
        items.append(MenuItem(27, "Preferences…", on_clicked=self._open_preferences))
        items.append(MenuItem(26, "Quit", on_clicked=self._quit))
        return items

    def _on_activate(self) -> None:
        if not self.engine.config.click_to_scan:
            return
        result = self.engine.request_click_scan()
        if result == "paused":
            send_notification("Scanner paused", "Resume watching before scanning from the tray icon")
        elif result == "busy":
            send_notification("Scan already running", "Wait for the current sheet to finish")

    def _on_preferences_saved(self, config):
        previous = self.engine.config.backend
        saved = self.engine.reload_config(config)
        if saved.backend != previous:
            try:
                self.engine.backend = select_backend(saved.backend)
            except Exception as exc:
                log.error("failed to switch backend to %s: %s", saved.backend, exc)
        loop = self._loop
        if loop is not None:
            loop.call_soon_threadsafe(self._apply_saved_ui, saved)
        else:
            self._apply_saved_ui(saved)
        return saved

    def _apply_saved_ui(self, saved) -> None:
        self.item.set_item_is_menu(not saved.click_to_scan)
        self._apply_status(self.engine.snapshot())

    def _open_preferences(self) -> None:
        if self.prefs is None or not self.prefs.url:
            log.error("preferences server is not running")
            return
        _xdg_open_url(self.prefs.url)

    def _toggle_pause(self) -> None:
        if self.engine.snapshot().paused:
            self.engine.resume()
        else:
            self.engine.pause()

    def _open_scans(self) -> None:
        path = self.engine.config.output_path()
        path.mkdir(parents=True, exist_ok=True)
        _xdg_open(path)

    def _open_log(self) -> None:
        path = log_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)
        _xdg_open(path)

    def _quit(self) -> None:
        log.info("quit requested from tray")
        self.request_stop()


def _xdg_open(path: Path) -> None:
    _xdg_open_url(str(path))


def _xdg_open_url(url: str) -> None:
    try:
        subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        try:
            import webbrowser

            webbrowser.open(url)
        except Exception as exc:
            log.error("failed to open %s: %s", url, exc)


def run_tray(engine: ScanEngine, config_path: Path | None = None) -> None:
    tray = TrayApp(engine, config_path=config_path)

    async def _main() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, tray.request_stop)
            except NotImplementedError:
                pass
        await tray.run()

    asyncio.run(_main())
