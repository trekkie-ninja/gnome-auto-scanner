"""GNOME StatusNotifier / AppIndicator tray UI."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from gnome_auto_scanner.engine import EngineState, EngineStatus, ScanEngine
from gnome_auto_scanner.icons import ensure_icons
from gnome_auto_scanner.logutil import get_logger
from gnome_auto_scanner.notify import send_notification
from gnome_auto_scanner.paths import log_file

log = get_logger()

APP_ID = "gnome-auto-scanner"


def load_indicator_module():
    try:
        gi.require_version("AyatanaAppIndicator3", "0.1")
        from gi.repository import AyatanaAppIndicator3 as AppIndicator

        return AppIndicator
    except (ValueError, ImportError):
        gi.require_version("AppIndicator3", "0.1")
        from gi.repository import AppIndicator3 as AppIndicator

        return AppIndicator


class TrayApp:
    def __init__(self, engine: ScanEngine) -> None:
        self.engine = engine
        self.icons = ensure_icons()
        self.AppIndicator = load_indicator_module()
        self.indicator = self.AppIndicator.Indicator.new(
            APP_ID,
            str(self.icons[EngineState.WATCHING]),
            self.AppIndicator.IndicatorCategory.APPLICATION_STATUS,
        )
        self.indicator.set_status(self.AppIndicator.IndicatorStatus.ACTIVE)
        self.indicator.set_title("GNOME Auto Scanner")
        self._last_saved: str | None = None
        self._last_state: EngineState | None = None
        self._last_error: str | None = None
        self._last_icon_state: EngineState | None = None
        self._updating = False
        self.menu = Gtk.Menu()
        self._build_menu()
        self.indicator.set_menu(self.menu)
        engine.add_listener(self._on_status)
        GLib.timeout_add(750, self._refresh)
        self._apply_status(engine.snapshot())

    def _on_status(self, status: EngineStatus) -> None:
        GLib.idle_add(self._apply_status, status)

    def _refresh(self) -> bool:
        self._apply_status(self.engine.snapshot())
        return True

    def _apply_status(self, status: EngineStatus) -> bool:
        if status.state != self._last_icon_state:
            icon = self.icons.get(status.state, self.icons[EngineState.WATCHING])
            self.indicator.set_icon_full(str(icon), status.label)
            self.indicator.set_title(f"Scanner: {status.label}")
            self._last_icon_state = status.state
        self._maybe_notify(status)
        self._update_menu(status)
        self._last_saved = status.last_saved
        self._last_state = status.state
        self._last_error = status.last_error
        return False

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

    def _build_menu(self) -> None:
        self.summary_item = self._label_item("Starting…")
        self.error_item = self._label_item("")
        self.stack_item = self._label_item("")
        self.menu.append(Gtk.SeparatorMenuItem())

        self.pause_item = self._action_item("Pause Watching", self._toggle_pause)
        self.scan_once_item = self._action_item("Scan Once", lambda *_: self.engine.scan_once())
        self.retry_item = self._action_item("Retry Now", lambda *_: self.engine.retry_now())
        self.menu.append(Gtk.SeparatorMenuItem())

        self.duplex_item = Gtk.RadioMenuItem.new_with_label(None, "Duplex (two-sided)")
        self.simplex_item = Gtk.RadioMenuItem.new_with_label_from_widget(
            self.duplex_item, "Simplex (one-sided)"
        )
        self.duplex_item.connect("toggled", self._on_duplex, True)
        self.simplex_item.connect("toggled", self._on_duplex, False)
        self.menu.append(self.duplex_item)
        self.menu.append(self.simplex_item)

        self.skip_item = Gtk.CheckMenuItem.new_with_label("Skip blank pages")
        self.skip_item.connect("toggled", self._on_skip)
        self.menu.append(self.skip_item)

        self.combine_item = Gtk.CheckMenuItem.new_with_label("Combine stack into one PDF")
        self.combine_item.connect("toggled", self._on_combine)
        self.menu.append(self.combine_item)
        self.finalize_item = self._action_item(
            "Finalize Combined PDF", lambda *_: self.engine.request_finalize_stack()
        )
        self.discard_item = self._action_item(
            "Discard Stack", lambda *_: self.engine.request_discard_stack()
        )

        self.color_item = Gtk.RadioMenuItem.new_with_label(None, "Color")
        self.gray_item = Gtk.RadioMenuItem.new_with_label_from_widget(self.color_item, "Gray")
        self.color_item.connect("toggled", self._on_mode, "color")
        self.gray_item.connect("toggled", self._on_mode, "gray")
        self.menu.append(self.color_item)
        self.menu.append(self.gray_item)

        self.dpi_items: dict[int, Gtk.RadioMenuItem] = {}
        dpi_group = None
        for dpi in (200, 300, 600):
            if dpi_group is None:
                item = Gtk.RadioMenuItem.new_with_label(None, f"{dpi} DPI")
                dpi_group = item
            else:
                item = Gtk.RadioMenuItem.new_with_label_from_widget(dpi_group, f"{dpi} DPI")
            item.connect("toggled", self._on_dpi, dpi)
            self.dpi_items[dpi] = item
            self.menu.append(item)

        self.menu.append(Gtk.SeparatorMenuItem())
        self._action_item("Open Scans Folder", lambda *_: self._open_scans())
        self._action_item("Reconnect / Rescan Devices", lambda *_: self.engine.reconnect())
        self._action_item("View Log", lambda *_: self._open_log())

        self.notes_item = Gtk.CheckMenuItem.new_with_label("Desktop notifications")
        self.notes_item.connect("toggled", self._on_notes)
        self.menu.append(self.notes_item)

        self.menu.append(Gtk.SeparatorMenuItem())
        self._action_item("Quit", lambda *_: self._quit())
        self.menu.show_all()
        self.error_item.hide()
        self.stack_item.hide()
        self.retry_item.hide()
        self.finalize_item.hide()
        self.discard_item.hide()

    def _update_menu(self, status: EngineStatus) -> None:
        self._updating = True
        scanner = status.scanner_name or "not detected"
        last = Path(status.last_saved).name if status.last_saved else "none"
        self.summary_item.set_label(
            f"{status.label}  ·  {scanner}  ·  {status.session_count} scan(s)  ·  last: {last}"
        )
        if status.last_error and status.state in (EngineState.ERROR, EngineState.WAITING, EngineState.JAM):
            self.error_item.set_label(f"Last error: {status.last_error}")
            self.error_item.show()
        else:
            self.error_item.hide()
        if status.combine or status.stack_pages:
            self.stack_item.set_label(f"Combine stack: {status.stack_pages} page(s) held")
            self.stack_item.show()
            self.finalize_item.show()
            self.discard_item.show()
            sensitive = status.stack_pages > 0
            self.finalize_item.set_sensitive(sensitive)
            self.discard_item.set_sensitive(sensitive)
        else:
            self.stack_item.hide()
            self.finalize_item.hide()
            self.discard_item.hide()

        self.pause_item.set_label("Resume Watching" if status.paused else "Pause Watching")
        if status.retry_now_available:
            self.retry_item.show()
        else:
            self.retry_item.hide()

        self.duplex_item.set_active(status.duplex)
        self.simplex_item.set_active(not status.duplex)
        self.skip_item.set_active(status.skip_blank)
        self.combine_item.set_active(status.combine)
        self.color_item.set_active(status.mode != "gray")
        self.gray_item.set_active(status.mode == "gray")
        for dpi, item in self.dpi_items.items():
            item.set_active(status.dpi == dpi)
        self.notes_item.set_active(status.notifications)
        self._updating = False

    def _label_item(self, text: str) -> Gtk.MenuItem:
        item = Gtk.MenuItem.new_with_label(text)
        item.set_sensitive(False)
        self.menu.append(item)
        return item

    def _action_item(self, text: str, callback) -> Gtk.MenuItem:
        item = Gtk.MenuItem.new_with_label(text)
        item.connect("activate", callback)
        self.menu.append(item)
        return item

    def _toggle_pause(self, *_args) -> None:
        if self.engine.snapshot().paused:
            self.engine.resume()
        else:
            self.engine.pause()

    def _on_duplex(self, item: Gtk.RadioMenuItem, duplex: bool) -> None:
        if self._updating or not item.get_active():
            return
        self.engine.update_config(duplex=duplex)

    def _on_mode(self, item: Gtk.RadioMenuItem, mode: str) -> None:
        if self._updating or not item.get_active():
            return
        self.engine.update_config(mode=mode)

    def _on_dpi(self, item: Gtk.RadioMenuItem, dpi: int) -> None:
        if self._updating or not item.get_active():
            return
        self.engine.update_config(dpi=dpi)

    def _on_skip(self, item: Gtk.CheckMenuItem) -> None:
        if self._updating:
            return
        self.engine.update_config(skip_blank=item.get_active())

    def _on_combine(self, item: Gtk.CheckMenuItem) -> None:
        if self._updating:
            return
        self.engine.update_config(combine=item.get_active())

    def _on_notes(self, item: Gtk.CheckMenuItem) -> None:
        if self._updating:
            return
        self.engine.update_config(notifications=item.get_active())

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
        self.engine.stop()
        Gtk.main_quit()


def _xdg_open(path: Path) -> None:
    opener = "xdg-open"
    try:
        subprocess.Popen([opener, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        log.error("failed to open %s: %s", path, exc)


def run_tray(engine: ScanEngine) -> None:
    # Keep a reference so the indicator is not garbage-collected.
    tray = TrayApp(engine)
    os.environ.setdefault("GTK_APP_ID", APP_ID)
    Gtk.main()
    tray.engine.stop()
