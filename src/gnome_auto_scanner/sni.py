"""Pure-Python org.kde.StatusNotifierItem service for GNOME AppIndicator."""

from collections.abc import Callable

from dbus_next.constants import PropertyAccess
from dbus_next.service import ServiceInterface, dbus_property, method, signal

SNI_INTERFACE = "org.kde.StatusNotifierItem"
SNI_OBJECT_PATH = "/StatusNotifierItem"
WATCHER_NAME = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"


class StatusNotifierItem(ServiceInterface):
    """One tray icon exported on the session bus."""

    def __init__(self, *, app_id: str, title: str, menu_path: str) -> None:
        super().__init__(SNI_INTERFACE)
        self._id = app_id
        self._title = title
        self._menu_path = menu_path
        self._icon_name = ""
        self._icon_theme_path = ""
        self._icon_pixmap: list = []
        self._tooltip_title = title
        self._tooltip_text = ""
        self._status = "Active"
        self._item_is_menu = True
        self._on_activate: Callable[[], None] | None = None

    @dbus_property(access=PropertyAccess.READ)
    def Category(self) -> "s":
        return "ApplicationStatus"

    @dbus_property(access=PropertyAccess.READ)
    def Id(self) -> "s":
        return self._id

    @dbus_property(access=PropertyAccess.READ)
    def Title(self) -> "s":
        return self._title

    @dbus_property(access=PropertyAccess.READ)
    def Status(self) -> "s":
        return self._status

    @dbus_property(access=PropertyAccess.READ)
    def WindowId(self) -> "i":
        # Signed int is required; GNOME hides the icon if this is uint32.
        return 0

    @dbus_property(access=PropertyAccess.READ)
    def IconName(self) -> "s":
        return self._icon_name

    @dbus_property(access=PropertyAccess.READ)
    def IconPixmap(self) -> "a(iiay)":
        return self._icon_pixmap

    @dbus_property(access=PropertyAccess.READ)
    def OverlayIconName(self) -> "s":
        return ""

    @dbus_property(access=PropertyAccess.READ)
    def OverlayIconPixmap(self) -> "a(iiay)":
        return []

    @dbus_property(access=PropertyAccess.READ)
    def AttentionIconName(self) -> "s":
        return ""

    @dbus_property(access=PropertyAccess.READ)
    def AttentionIconPixmap(self) -> "a(iiay)":
        return []

    @dbus_property(access=PropertyAccess.READ)
    def AttentionMovieName(self) -> "s":
        return ""

    @dbus_property(access=PropertyAccess.READ)
    def IconAccessibleDesc(self) -> "s":
        return self._tooltip_title

    @dbus_property(access=PropertyAccess.READ)
    def AttentionAccessibleDesc(self) -> "s":
        return ""

    @dbus_property(access=PropertyAccess.READ)
    def OverlayIconAccessibleDesc(self) -> "s":
        return ""

    @dbus_property(access=PropertyAccess.READ)
    def IconThemePath(self) -> "s":
        return self._icon_theme_path

    @dbus_property(access=PropertyAccess.READ)
    def ToolTip(self) -> "(sa(iiay)ss)":
        return ["", self._icon_pixmap, self._tooltip_title, self._tooltip_text]

    @dbus_property(access=PropertyAccess.READ)
    def ItemIsMenu(self) -> "b":
        return self._item_is_menu

    @dbus_property(access=PropertyAccess.READ)
    def Menu(self) -> "o":
        return self._menu_path

    @method()
    def Activate(self, x: "i", y: "i"):
        if self._on_activate:
            self._on_activate()

    @method()
    def SecondaryActivate(self, x: "i", y: "i"):
        if self._on_activate:
            self._on_activate()

    @method()
    def ContextMenu(self, x: "i", y: "i"):
        return None

    @method()
    def Scroll(self, delta: "i", orientation: "s"):
        return None

    @signal()
    def NewTitle(self):
        return None

    @signal()
    def NewIcon(self):
        return None

    @signal()
    def NewAttentionIcon(self):
        return None

    @signal()
    def NewOverlayIcon(self):
        return None

    @signal()
    def NewToolTip(self):
        return None

    @signal()
    def NewStatus(self) -> "s":
        return self._status

    def set_icon(self, *, name: str, theme_path: str, pixmap: list) -> None:
        self._icon_name = name
        self._icon_theme_path = theme_path
        self._icon_pixmap = pixmap
        self.NewIcon()

    def set_tooltip(self, title: str, text: str = "") -> None:
        self._tooltip_title = title
        self._tooltip_text = text
        self.NewToolTip()

    def set_title(self, title: str) -> None:
        self._title = title
        self.NewTitle()

    def set_activate(self, callback: Callable[[], None] | None) -> None:
        self._on_activate = callback

    def set_item_is_menu(self, item_is_menu: bool) -> None:
        value = bool(item_is_menu)
        if value == self._item_is_menu:
            return
        self._item_is_menu = value
        self.emit_properties_changed({"ItemIsMenu": value})


async def register_with_watcher(bus, service_name: str) -> None:
    introspection = await bus.introspect(WATCHER_NAME, WATCHER_PATH)
    obj = bus.get_proxy_object(WATCHER_NAME, WATCHER_PATH, introspection)
    iface = obj.get_interface(WATCHER_NAME)
    try:
        await iface.call_register_status_notifier_item(service_name)
    except Exception:
        await iface.call_register_status_notifier_item(SNI_OBJECT_PATH)
