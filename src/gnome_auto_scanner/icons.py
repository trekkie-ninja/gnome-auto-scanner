"""Style 1 GNOME-symbolic tray icons, supersampled for 22px top-bar size."""

from __future__ import annotations

from enum import Enum
from pathlib import Path

from PIL import Image, ImageDraw

from gnome_auto_scanner.paths import cache_dir

ICON_SIZES = (22, 24, 48)
SUPER_SAMPLE = 8

WHITE = (246, 245, 244, 255)
MUTED = (154, 153, 150, 255)
GREEN = (46, 194, 126, 255)
CYAN = (53, 208, 232, 255)
AMBER = (246, 211, 45, 255)
RED = (237, 51, 59, 255)
DARK = (36, 36, 36, 255)
SLASH = (220, 220, 220, 255)


class TrayIconName(str, Enum):
    READY = "ready"
    SCANNING = "scanning"
    SAVED = "saved"
    PAUSED = "paused"
    ERROR = "error"
    OFFLINE = "offline"


def icon_dir() -> Path:
    path = cache_dir() / "icons"
    path.mkdir(parents=True, exist_ok=True)
    return path


def ensure_icons() -> dict[TrayIconName, Path]:
    directory = icon_dir()
    icons: dict[TrayIconName, Path] = {}
    for state in TrayIconName:
        path = directory / f"style1-{state.value}.png"
        render_icon(state, 48).save(path)
        icons[state] = path
    return icons


def render_icon(state: TrayIconName, size: int = 22) -> Image.Image:
    canvas = size * SUPER_SAMPLE
    image = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    muted = state in (TrayIconName.PAUSED, TrayIconName.OFFLINE)
    _draw_scanner(draw, canvas, MUTED if muted else WHITE)
    if state == TrayIconName.READY:
        _draw_led(draw, canvas, GREEN)
    elif state == TrayIconName.SCANNING:
        _draw_beam(draw, canvas)
    elif state == TrayIconName.SAVED:
        _draw_badge(draw, canvas, GREEN, "check")
    elif state == TrayIconName.PAUSED:
        _draw_badge(draw, canvas, AMBER, "pause")
    elif state == TrayIconName.ERROR:
        _draw_badge(draw, canvas, RED, "bang")
    elif state == TrayIconName.OFFLINE:
        _draw_slash(draw, canvas)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def icon_pixmaps(state: TrayIconName) -> list:
    pixmaps = []
    for size in ICON_SIZES:
        pixmaps.extend(_image_to_pixmap(render_icon(state, size)))
    return pixmaps


def png_to_sni_pixmap(path: Path) -> list:
    """Return SNI IconPixmap data: ARGB32 in network (big-endian) byte order."""
    with Image.open(path) as image:
        return _image_to_pixmap(image.convert("RGBA"))


def _image_to_pixmap(image: Image.Image) -> list:
    rgba = image.convert("RGBA")
    width, height = rgba.size
    raw = rgba.tobytes()
    argb = bytearray(len(raw))
    for index in range(0, len(raw), 4):
        red, green, blue, alpha = raw[index : index + 4]
        argb[index : index + 4] = bytes((alpha, red, green, blue))
    return [[width, height, bytes(argb)]]


def _xy(canvas: int, x: float, y: float) -> tuple[float, float]:
    return (x / 22.0) * canvas, (y / 22.0) * canvas


def _box(canvas: int, x0: float, y0: float, x1: float, y1: float) -> tuple[float, float, float, float]:
    left, top = _xy(canvas, x0, y0)
    right, bottom = _xy(canvas, x1, y1)
    return (left, top, right, bottom)


def _draw_scanner(draw: ImageDraw.ImageDraw, canvas: int, color: tuple[int, int, int, int]) -> None:
    # Paper feeding into the top slot.
    draw.rounded_rectangle(_box(canvas, 6.2, 1.2, 15.8, 7.4), radius=canvas * 0.03, fill=color)
    line = (color[0], color[1], color[2], 90)
    for y in (2.6, 3.8, 5.0):
        draw.line([_xy(canvas, 7.6, y), _xy(canvas, 14.4, y)], fill=line, width=max(1, canvas // 48))
    # Scanner body and output lip.
    draw.rounded_rectangle(_box(canvas, 2.0, 6.6, 20.0, 16.2), radius=canvas * 0.08, fill=color)
    draw.rounded_rectangle(_box(canvas, 4.4, 15.4, 17.6, 20.4), radius=canvas * 0.05, fill=color)
    slot = (color[0] // 3, color[1] // 3, color[2] // 3, 180)
    draw.rounded_rectangle(_box(canvas, 4.6, 9.4, 17.4, 12.2), radius=canvas * 0.04, fill=slot)


def _draw_led(draw: ImageDraw.ImageDraw, canvas: int, color: tuple[int, int, int, int]) -> None:
    draw.ellipse(_box(canvas, 16.3, 9.7, 19.1, 12.5), fill=color)


def _draw_beam(draw: ImageDraw.ImageDraw, canvas: int) -> None:
    draw.rounded_rectangle(_box(canvas, 4.2, 9.7, 17.8, 11.9), radius=canvas * 0.04, fill=CYAN)


def _draw_badge(
    draw: ImageDraw.ImageDraw,
    canvas: int,
    color: tuple[int, int, int, int],
    mark: str,
) -> None:
    draw.ellipse(_box(canvas, 12.4, 12.2, 21.4, 21.2), fill=color)
    if mark == "check":
        draw.line(
            [_xy(canvas, 14.4, 16.8), _xy(canvas, 16.2, 18.6), _xy(canvas, 19.4, 14.8)],
            fill=WHITE,
            width=max(2, canvas // 18),
        )
    elif mark == "pause":
        draw.rectangle(_box(canvas, 15.3, 14.6, 16.5, 18.8), fill=DARK)
        draw.rectangle(_box(canvas, 17.4, 14.6, 18.6, 18.8), fill=DARK)
    elif mark == "bang":
        draw.rectangle(_box(canvas, 16.4, 14.4, 17.6, 17.6), fill=WHITE)
        draw.rectangle(_box(canvas, 16.4, 18.3, 17.6, 19.5), fill=WHITE)


def _draw_slash(draw: ImageDraw.ImageDraw, canvas: int) -> None:
    width = max(3, canvas // 12)
    draw.line([_xy(canvas, 3.2, 3.0), _xy(canvas, 18.8, 19.2)], fill=DARK, width=width + canvas // 28)
    draw.line([_xy(canvas, 3.2, 3.0), _xy(canvas, 18.8, 19.2)], fill=SLASH, width=width)
