from __future__ import annotations

from pathlib import Path

from gnome_auto_scanner.config import AppConfig, load_config, save_config


def test_defaults_match_user_preferences():
    cfg = AppConfig().normalized()
    assert cfg.duplex is True
    assert cfg.dpi == 300
    assert cfg.mode == "color"
    assert cfg.skip_blank is False
    assert cfg.combine is False
    assert cfg.output_dir.endswith("Nextcloud/scans")
    assert cfg.backend == "auto"
    assert cfg.filename_pattern == "scan_{timestamp}"
    assert cfg.click_to_scan is True


def test_config_round_trip(tmp_path: Path):
    path = tmp_path / "config.toml"
    original = AppConfig(
        duplex=False,
        dpi=600,
        mode="gray",
        skip_blank=True,
        combine=True,
        output_dir=str(tmp_path / "out"),
        notifications=False,
        paused=True,
        sheet_timeout=90,
        backend="sane",
    )
    save_config(original, path)
    loaded = load_config(path)
    assert loaded.duplex is False
    assert loaded.dpi == 600
    assert loaded.mode == "gray"
    assert loaded.skip_blank is True
    assert loaded.combine is True
    assert loaded.notifications is False
    assert loaded.paused is True
    assert loaded.sheet_timeout == 90
    assert Path(loaded.output_dir) == tmp_path / "out"
    assert loaded.backend == "sane"
    assert loaded.click_to_scan is True


def test_invalid_dpi_and_mode_are_normalized(tmp_path: Path):
    path = tmp_path / "config.toml"
    path.write_text(
        "\n".join(
            [
                "[scan]",
                "dpi = 123",
                'mode = "sepia"',
                "duplex = true",
                "",
            ]
        ),
        encoding="utf-8",
    )
    loaded = load_config(path)
    assert loaded.dpi == 300
    assert loaded.mode == "color"


def test_missing_config_returns_defaults(tmp_path: Path):
    loaded = load_config(tmp_path / "missing.toml")
    assert loaded.duplex is True
    assert loaded.skip_blank is False
