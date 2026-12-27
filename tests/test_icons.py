from gnome_auto_scanner.icons import ICON_SIZES, TrayIconName, icon_pixmaps, render_icon


def test_all_six_icon_states_render_distinct_pixmaps():
    renders = {}
    for state in TrayIconName:
        pixmaps = icon_pixmaps(state)
        assert [item[0] for item in pixmaps] == list(ICON_SIZES)
        for width, height, data in pixmaps:
            assert width == height
            assert len(data) == width * height * 4
            assert any(byte != 0 for byte in data)
        renders[state] = render_icon(state, 22).tobytes()
    assert len(set(renders.values())) == len(TrayIconName)


def test_ready_icon_has_green_led_and_scanning_has_cyan_beam():
    ready = render_icon(TrayIconName.READY, 22)
    scanning = render_icon(TrayIconName.SCANNING, 22)
    assert _has_color(ready, (46, 194, 126))
    assert _has_color(scanning, (53, 208, 232))
    assert not _has_color(ready, (53, 208, 232))


def _has_color(image, rgb: tuple[int, int, int], tolerance: int = 40) -> bool:
    pixels = image.convert("RGBA").get_flattened_data()
    for red, green, blue, alpha in pixels:
        if alpha < 80:
            continue
        if (
            abs(red - rgb[0]) <= tolerance
            and abs(green - rgb[1]) <= tolerance
            and abs(blue - rgb[2]) <= tolerance
        ):
            return True
    return False
