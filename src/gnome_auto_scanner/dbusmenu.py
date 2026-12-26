"""Pure-Python com.canonical.dbusmenu service for the tray menu."""

from collections.abc import Callable
from dataclasses import dataclass, field

from dbus_next import Variant
from dbus_next.constants import PropertyAccess
from dbus_next.service import ServiceInterface, dbus_property, method, signal

DBUSMENU_INTERFACE = "com.canonical.dbusmenu"
MENU_OBJECT_PATH = "/MenuBar"
ROOT_ID = 0


@dataclass
class MenuItem:
    id: int
    label: str = ""
    enabled: bool = True
    visible: bool = True
    type: str = "standard"
    toggle_type: str = ""
    toggle_state: int = 0
    on_clicked: Callable[[], None] | None = field(default=None, repr=False)


def item_properties(item: MenuItem, requested: list[str] | None = None) -> dict[str, Variant]:
    full = {
        "label": Variant("s", item.label),
        "enabled": Variant("b", item.enabled),
        "visible": Variant("b", item.visible),
        "type": Variant("s", item.type),
    }
    if item.toggle_type:
        full["toggle-type"] = Variant("s", item.toggle_type)
        full["toggle-state"] = Variant("i", int(item.toggle_state))
    if not requested:
        return full
    return {key: value for key, value in full.items() if key in requested}


def build_layout(items: list[MenuItem], property_names: list[str] | None = None) -> list:
    children = []
    for item in items:
        if not item.visible:
            continue
        children.append(
            Variant(
                "(ia{sv}av)",
                [item.id, item_properties(item, property_names), []],
            )
        )
    root_props = {"children-display": Variant("s", "submenu")}
    return [ROOT_ID, root_props, children]


class DBusMenu(ServiceInterface):
    def __init__(self, items: list[MenuItem] | None = None) -> None:
        super().__init__(DBUSMENU_INTERFACE)
        self._items = items or []
        self._revision = 1

    @dbus_property(access=PropertyAccess.READ)
    def Version(self) -> "u":
        return 3

    @dbus_property(access=PropertyAccess.READ)
    def TextDirection(self) -> "s":
        return "ltr"

    @dbus_property(access=PropertyAccess.READ)
    def Status(self) -> "s":
        return "normal"

    @dbus_property(access=PropertyAccess.READ)
    def IconThemePath(self) -> "as":
        return []

    @method()
    def GetLayout(
        self,
        parentId: "i",
        recursionDepth: "i",
        propertyNames: "as",
    ) -> "u(ia{sv}av)":
        if parentId != ROOT_ID:
            return [self._revision, [parentId, {}, []]]
        return [self._revision, build_layout(self._items, propertyNames)]

    @method()
    def GetGroupProperties(self, ids: "ai", propertyNames: "as") -> "a(ia{sv})":
        result = []
        wanted = set(ids) if ids else {item.id for item in self._items}
        for item in self._items:
            if item.id in wanted:
                result.append([item.id, item_properties(item, propertyNames)])
        return result

    @method()
    def GetProperty(self, id: "i", name: "s") -> "v":
        item = self._find(id)
        if item is None:
            return Variant("s", "")
        props = item_properties(item, [name])
        return props.get(name, Variant("s", ""))

    @method()
    def Event(self, id: "i", eventId: "s", data: "v", timestamp: "u"):
        if eventId == "clicked":
            self._activate(id)

    @method()
    def EventGroup(self, events: "a(isvu)") -> "ai":
        missing = []
        for event in events:
            item_id, event_id, _data, _ts = event
            if self._find(item_id) is None:
                missing.append(item_id)
                continue
            if event_id == "clicked":
                self._activate(item_id)
        return missing

    @method()
    def AboutToShow(self, id: "i") -> "b":
        return False

    @method()
    def AboutToShowGroup(self, ids: "ai") -> "aiai":
        return [[], []]

    @signal()
    def LayoutUpdated(self) -> "ui":
        return [self._revision, ROOT_ID]

    @signal()
    def ItemsPropertiesUpdated(self) -> "a(ia{sv})a(ias)":
        return [[], []]

    @signal()
    def ItemActivationRequested(self) -> "iu":
        return [0, 0]

    def replace_items(self, items: list[MenuItem]) -> None:
        changed = [_snapshot(item) for item in items] != [_snapshot(item) for item in self._items]
        self._items = items
        if changed:
            self._revision += 1
            self.LayoutUpdated()

    def _activate(self, item_id: int) -> None:
        item = self._find(item_id)
        if item is not None and item.enabled and item.on_clicked is not None:
            item.on_clicked()

    def _find(self, item_id: int) -> MenuItem | None:
        for item in self._items:
            if item.id == item_id:
                return item
        return None


def _snapshot(item: MenuItem) -> tuple:
    return (
        item.id,
        item.label,
        item.enabled,
        item.visible,
        item.type,
        item.toggle_type,
        item.toggle_state,
    )
