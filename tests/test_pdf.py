from __future__ import annotations

from pathlib import Path

from gnome_auto_scanner.pdf import images_to_pdf, is_blank, planned_name
from tests.conftest import write_page


def test_atomic_pdf_creation(tmp_path: Path):
    page = write_page(tmp_path / "page-1.png")
    dest = planned_name(tmp_path / "out", stamp="2026-12-26_21-00-00")
    saved = images_to_pdf([page], dest, work_dir=tmp_path / "cache")
    assert saved.exists()
    assert saved.suffix == ".pdf"
    assert saved.stat().st_size > 0
    leftovers = list((tmp_path / "out").glob("*.partial")) + list((tmp_path / "out").glob(".*.partial"))
    assert leftovers == []


def test_pdf_does_not_overwrite_existing_name(tmp_path: Path):
    page = write_page(tmp_path / "page-1.png")
    dest = tmp_path / "out" / "scan_same.pdf"
    first = images_to_pdf([page], dest, work_dir=tmp_path / "cache")
    second = images_to_pdf([page], dest, work_dir=tmp_path / "cache")
    assert first != second
    assert first.exists() and second.exists()


def test_corrupt_image_is_rejected(tmp_path: Path):
    bad = tmp_path / "page-1.png"
    bad.write_bytes(b"not-a-png")
    dest = tmp_path / "out" / "scan.pdf"
    try:
        images_to_pdf([bad], dest, work_dir=tmp_path / "cache")
    except Exception:
        pass
    else:
        raise AssertionError("expected corrupt image to fail")
    assert not dest.exists()
    assert list((tmp_path / "cache").glob("*.partial")) == []


def test_blank_detection(tmp_path: Path):
    blank = write_page(tmp_path / "blank.png", blank=True)
    ink = write_page(tmp_path / "ink.png", blank=False)
    assert is_blank(blank) is True
    assert is_blank(ink) is False
