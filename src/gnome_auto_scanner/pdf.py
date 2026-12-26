"""Atomic PDF creation from scanned page images."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from PIL import Image

from gnome_auto_scanner.paths import cache_dir
from gnome_auto_scanner.sane import ScanError


def natural_key(path: Path) -> list:
    parts = re.split(r"(\d+)", path.name)
    return [int(part) if part.isdigit() else part for part in parts]


def is_blank(path: Path, coverage: float = 0.004) -> bool:
    """True when almost no pixel is darker than near-white."""
    with Image.open(path) as im:
        gray = im.convert("L")
        gray.thumbnail((900, 900))
        hist = gray.histogram()
        total = sum(hist) or 1
        dark = sum(hist[:240])
        return (dark / total) < coverage


def validate_image(path: Path) -> None:
    if not path.exists() or path.stat().st_size <= 0:
        raise ScanError(f"Scan produced an empty image: {path.name}")
    try:
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            im.load()
    except Exception as exc:
        raise ScanError(f"Scan produced a corrupt image {path.name}: {exc}") from exc


def planned_name(
    outdir: Path,
    stamp: str | None = None,
    *,
    pattern: str | None = None,
    seq: int = 1,
    now: datetime | None = None,
) -> Path:
    from gnome_auto_scanner.filename import DEFAULT_FILENAME_PATTERN, render_filename

    if pattern:
        return outdir / render_filename(pattern, seq=seq, now=now)
    stamp = stamp or (now or datetime.now()).strftime("%Y-%m-%d_%H-%M-%S")
    if stamp:
        return outdir / render_filename(f"scan_{stamp}", seq=seq, now=now)
    return outdir / render_filename(DEFAULT_FILENAME_PATTERN, seq=seq, now=now)


def images_to_pdf(images: list[Path], dest: Path, work_dir: Path | None = None) -> Path:
    """Write a PDF atomically. Never leaves a partial file in dest's directory."""
    import img2pdf

    if not images:
        raise ScanError("No pages to write")
    for image in images:
        validate_image(image)

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_root = work_dir or cache_dir()
    tmp_root.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="gnome-auto-scanner-", suffix=".partial", dir=tmp_root)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with tmp.open("wb") as fh:
            fh.write(img2pdf.convert([str(path) for path in images]))
        if tmp.stat().st_size <= 0:
            raise ScanError("PDF conversion produced an empty file")
        final = dest
        n = 0
        while True:
            try:
                os.link(tmp, final)
                break
            except FileExistsError:
                n += 1
                final = dest.with_name(f"{dest.stem}_{n:02d}{dest.suffix}")
                if n > 999:
                    raise ScanError(f"Could not find a free filename near {dest}")
            except OSError:
                partial = final.with_name(f".{final.name}.partial")
                shutil.copyfile(tmp, partial)
                os.replace(partial, final)
                break
        tmp.unlink(missing_ok=True)
        return final
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def apply_skip_blank(sheet: list[Path], skip: bool, coverage: float) -> list[Path]:
    if not skip:
        return sheet
    return [path for path in sheet if not is_blank(path, coverage)]
