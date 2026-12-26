"""Generate tray icons and convert them to StatusNotifier pixmaps."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from gnome_auto_scanner.engine import EngineState
from gnome_auto_scanner.paths import cache_dir

STATE_COLORS = {
    EngineState.WATCHING: (46, 160, 67, 255),
    EngineState.SCANNING: (31, 111, 235, 255),
    EngineState.PAUSED: (110, 118, 129, 255),
    EngineState.WAITING: (191, 135, 0, 255),
    EngineState.ERROR: (207, 34, 46, 255),
    EngineState.JAM: (188, 76, 0, 255),
}


def icon_dir() -> Path:
    path = cache_dir() / "icons"
    path.mkdir(parents=True, exist_ok=True)
    return path


def ensure_icons() -> dict[EngineState, Path]:
    directory = icon_dir()
    icons: dict[EngineState, Path] = {}
    for state, color in STATE_COLORS.items():
        path = directory / f"{state.value}.png"
        if not path.exists():
            _draw_icon(path, color, state)
        icons[state] = path
    return icons


def png_to_sni_pixmap(path: Path) -> list:
    """Return SNI IconPixmap data: ARGB32 in network (big-endian) byte order."""
    with Image.open(path) as image:
        rgba = image.convert("RGBA")
        width, height = rgba.size
        raw = rgba.tobytes()
    argb = bytearray(len(raw))
    for index in range(0, len(raw), 4):
        red, green, blue, alpha = raw[index : index + 4]
        argb[index : index + 4] = bytes((alpha, red, green, blue))
    return [[width, height, bytes(argb)]]


def _draw_icon(path: Path, color: tuple[int, int, int, int], state: EngineState) -> None:
    size = 64
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((4, 10, 60, 54), radius=8, fill=color)
    draw.rectangle((14, 20, 50, 28), fill=(255, 255, 255, 230))
    draw.rectangle((18, 34, 46, 46), outline=(255, 255, 255, 230), width=3)
    if state == EngineState.PAUSED:
        draw.rectangle((24, 36, 29, 44), fill=(255, 255, 255, 255))
        draw.rectangle((35, 36, 40, 44), fill=(255, 255, 255, 255))
    elif state == EngineState.ERROR:
        draw.line((26, 36, 38, 46), fill=(255, 255, 255, 255), width=3)
        draw.line((38, 36, 26, 46), fill=(255, 255, 255, 255), width=3)
    elif state == EngineState.WAITING:
        draw.ellipse((28, 36, 36, 44), outline=(255, 255, 255, 255), width=3)
    elif state == EngineState.JAM:
        draw.polygon([(32, 34), (40, 46), (24, 46)], outline=(255, 255, 255, 255))
        draw.rectangle((31, 38, 33, 42), fill=(255, 255, 255, 255))
        draw.rectangle((31, 43, 33, 45), fill=(255, 255, 255, 255))
    image.save(path)
