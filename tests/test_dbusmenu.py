from gnome_auto_scanner.dbusmenu import MenuItem, build_layout, item_properties
from gnome_auto_scanner.engine import EngineState
from gnome_auto_scanner.icons import ensure_icons, png_to_sni_pixmap


def test_menu_layout_includes_toggle_properties():
    items = [
        MenuItem(1, "Watching / Ready", enabled=False),
        MenuItem(2, type="separator"),
        MenuItem(3, "Duplex (two-sided)", toggle_type="radio", toggle_state=1),
        MenuItem(4, "Skip blank pages", toggle_type="checkmark", toggle_state=0),
        MenuItem(5, "Retry Now", visible=False),
    ]
    layout = build_layout(items, [])
    children = layout[2]
    labels = [child.value[1]["label"].value for child in children]
    assert "Watching / Ready" in labels
    assert "Retry Now" not in labels
    duplex = next(child.value for child in children if child.value[0] == 3)
    assert duplex[1]["toggle-type"].value == "radio"
    assert duplex[1]["toggle-state"].value == 1


def test_item_properties_filter():
    item = MenuItem(9, "Color", toggle_type="radio", toggle_state=1)
    props = item_properties(item, ["label", "toggle-state"])
    assert set(props) == {"label", "toggle-state"}


def test_sni_pixmap_is_argb(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    icons = ensure_icons()
    pixmap = png_to_sni_pixmap(icons[EngineState.WATCHING])
    width, height, data = pixmap[0]
    assert width == 64 and height == 64
    assert len(data) == width * height * 4
