"""Render and sanitize PDF filenames from user patterns."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

DEFAULT_FILENAME_PATTERN = "scan_{timestamp}"
_UNSAFE = re.compile(r'[<>:"|?*\x00-\x1f]')
_PLACEHOLDERS = {
    "timestamp": "%Y-%m-%d_%H-%M-%S",
    "date": "%Y-%m-%d",
    "time": "%H-%M-%S",
}


class FilenamePatternError(ValueError):
    """Raised when a filename pattern cannot produce a safe PDF name."""


def render_filename(
    pattern: str,
    *,
    seq: int = 1,
    now: datetime | None = None,
) -> str:
    """Return a sanitized PDF filename for the given pattern."""
    raw = (pattern or DEFAULT_FILENAME_PATTERN).strip() or DEFAULT_FILENAME_PATTERN
    moment = now or datetime.now()
    rendered = raw
    for name, fmt in _PLACEHOLDERS.items():
        rendered = rendered.replace("{" + name + "}", moment.strftime(fmt))
    rendered = rendered.replace("{seq}", f"{max(1, int(seq)):04d}")
    if "{" in rendered or "}" in rendered:
        raise FilenamePatternError(
            "Unknown placeholder in filename pattern. Use {timestamp}, {date}, {time}, or {seq}."
        )
    if "%" in rendered:
        try:
            rendered = moment.strftime(rendered)
        except ValueError as exc:
            raise FilenamePatternError(f"Invalid strftime token in filename pattern: {exc}") from exc
    return sanitize_filename(rendered)


def sanitize_filename(name: str) -> str:
    cleaned = Path(str(name).replace("\\", "/")).name
    cleaned = _UNSAFE.sub("_", cleaned).strip(" .")
    cleaned = cleaned.replace("..", "_")
    if not cleaned:
        raise FilenamePatternError("Filename pattern produced an empty name")
    if cleaned.lower().endswith(".pdf"):
        stem = cleaned[:-4].rstrip(" .")
        if not stem:
            raise FilenamePatternError("Filename pattern produced an empty name")
        return f"{stem}.pdf"
    return f"{cleaned}.pdf"


def preview_filename(pattern: str, *, seq: int = 1, now: datetime | None = None) -> str:
    return render_filename(pattern, seq=seq, now=now)


def validate_pattern(pattern: str) -> str:
    render_filename(pattern, seq=1, now=datetime(2026, 12, 26, 21, 0, 0))
    return (pattern or DEFAULT_FILENAME_PATTERN).strip() or DEFAULT_FILENAME_PATTERN
