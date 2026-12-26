from __future__ import annotations

from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from gnome_auto_scanner.config import AppConfig, load_config
from gnome_auto_scanner.engine import ScanEngine
from gnome_auto_scanner.preferences import PreferencesServer
from tests.fakes import ScriptedBackend


def _get(url: str) -> str:
    with urlopen(url) as response:
        return response.read().decode("utf-8")


def _post(url: str, data: dict[str, str]) -> tuple[int, str]:
    body = urlencode(data).encode("utf-8")
    request = Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urlopen(request) as response:
            return response.status, response.read().decode("utf-8")
    except HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def test_preferences_get_post_csrf_save_and_hot_reload(tmp_path: Path, xdg: Path):
    config_path = tmp_path / "config.toml"
    output = tmp_path / "custom-scans"
    config = AppConfig(output_dir=str(tmp_path / "scans"), filename_pattern="scan_{timestamp}").normalized()
    engine = ScanEngine(config, ScriptedBackend(), config_path=config_path, cache=tmp_path / "cache", persist=True)
    saved: dict[str, AppConfig] = {}

    def on_save(new_config: AppConfig) -> AppConfig:
        saved["config"] = engine.reload_config(new_config)
        return saved["config"]

    server = PreferencesServer(get_config=lambda: engine.config, on_save=on_save, config_path=config_path)
    url = server.start()
    try:
        page = _get(url)
        assert "Scanner Preferences" in page
        assert server.token in page
        assert "Left-click tray icon to scan" in page

        preview = _get(url + "preview?pattern=scan_%7Bdate%7D")
        assert "scan_2026-" in preview or '"ok": true' in preview

        status, body = _post(url + "save", {"output_dir": str(output), "filename_pattern": "scan_{timestamp}"})
        assert status == 400
        assert "CSRF" in body

        status, body = _post(
            url + "save",
            {
                "csrf": server.token,
                "output_dir": str(output),
                "filename_pattern": "doc_{date}_{seq}",
                "backend": "simulate",
                "dpi": "600",
                "mode": "gray",
                "poll_interval": "2.5",
                "duplex_present": "1",
                "skip_blank_present": "1",
                "combine_present": "1",
                "click_to_scan_present": "1",
                "notifications_present": "1",
                "notifications": "1",
            },
        )
        assert status == 200
        assert "Saved" in body
        assert output.is_dir()
        loaded = load_config(config_path)
        assert loaded.output_dir == str(output)
        assert loaded.filename_pattern == "doc_{date}_{seq}"
        assert loaded.backend == "simulate"
        assert loaded.dpi == 600
        assert loaded.mode == "gray"
        assert loaded.click_to_scan is False
        assert engine.config.filename_pattern == "doc_{date}_{seq}"
        assert engine.config.click_to_scan is False
        assert engine.config.dpi == 600
    finally:
        server.stop()


def test_preferences_rejects_bad_pattern(tmp_path: Path, xdg: Path):
    config = AppConfig(output_dir=str(tmp_path / "scans")).normalized()
    engine = ScanEngine(config, ScriptedBackend(), cache=tmp_path / "cache", persist=False)
    server = PreferencesServer(
        get_config=lambda: engine.config,
        on_save=engine.reload_config,
        config_path=tmp_path / "config.toml",
    )
    url = server.start()
    try:
        status, body = _post(
            url + "save",
            {
                "csrf": server.token,
                "output_dir": str(tmp_path / "scans"),
                "filename_pattern": "scan_{invoice}",
                "click_to_scan_present": "1",
                "click_to_scan": "1",
            },
        )
        assert status == 400
        assert "Unknown placeholder" in body
    finally:
        server.stop()
