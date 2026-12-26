from datetime import datetime
from pathlib import Path

from gnome_auto_scanner.filename import (
    FilenamePatternError,
    render_filename,
    sanitize_filename,
)
from gnome_auto_scanner.pdf import planned_name


NOW = datetime(2026, 12, 26, 21, 5, 9)


def test_default_timestamp_pattern():
    assert render_filename("scan_{timestamp}", now=NOW) == "scan_2026-12-26_21-05-09.pdf"


def test_named_placeholders_and_seq():
    name = render_filename("{date}_{time}_{seq}", seq=7, now=NOW)
    assert name == "2026-12-26_21-05-09_0007.pdf"


def test_strftime_tokens():
    assert render_filename("scan_%Y%m%d", now=NOW) == "scan_20261226.pdf"


def test_sanitizes_path_and_unsafe_characters():
    assert sanitize_filename("../evil/scan:1?.pdf") == "scan_1_.pdf"
    assert render_filename("scan_{date}/../x", now=NOW) == "x.pdf"


def test_guarantees_pdf_suffix():
    assert sanitize_filename("notes") == "notes.pdf"
    assert sanitize_filename("notes.PDF") == "notes.pdf"


def test_unknown_placeholder_rejected():
    try:
        render_filename("scan_{invoice}", now=NOW)
    except FilenamePatternError:
        return
    raise AssertionError("expected FilenamePatternError")


def test_planned_name_uses_pattern(tmp_path: Path):
    dest = planned_name(tmp_path, pattern="doc_{seq}", seq=3, now=NOW)
    assert dest.name == "doc_0003.pdf"
