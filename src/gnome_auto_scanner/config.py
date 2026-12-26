"""Load and persist XDG TOML settings."""

from __future__ import annotations

import tomllib
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from gnome_auto_scanner.filename import DEFAULT_FILENAME_PATTERN, FilenamePatternError, validate_pattern
from gnome_auto_scanner.paths import config_dir, config_file, default_output_dir

ALLOWED_DPI = (200, 300, 600)
ALLOWED_MODES = ("color", "gray")


def _expand(path: str | Path) -> Path:
    return Path(path).expanduser()


@dataclass
class AppConfig:
    duplex: bool = True
    dpi: int = 300
    mode: str = "color"
    skip_blank: bool = False
    combine: bool = False
    output_dir: str = field(default_factory=lambda: str(default_output_dir()))
    device: str = ""
    backend: str = "auto"
    filename_pattern: str = "scan_{timestamp}"
    click_to_scan: bool = True
    poll_interval: float = 1.5
    sheet_timeout: float = 120.0
    list_timeout: float = 20.0
    reconnect_interval: float = 8.0
    retry_backoff_max: float = 30.0
    max_retries: int = 5
    notifications: bool = True
    paused: bool = False
    blank_coverage: float = 0.004

    def output_path(self) -> Path:
        return _expand(self.output_dir)

    def normalized(self) -> AppConfig:
        dpi = int(self.dpi)
        if dpi not in ALLOWED_DPI:
            dpi = 300
        mode = str(self.mode).strip().lower()
        if mode in ("grey", "grayscale"):
            mode = "gray"
        if mode not in ALLOWED_MODES:
            mode = "color"
        poll = max(0.2, float(self.poll_interval))
        timeout = max(5.0, float(self.sheet_timeout))
        list_timeout = max(3.0, float(self.list_timeout))
        reconnect = max(1.0, float(self.reconnect_interval))
        backoff_max = max(1.0, float(self.retry_backoff_max))
        retries = max(1, int(self.max_retries))
        coverage = min(0.2, max(0.0001, float(self.blank_coverage)))
        pattern = str(self.filename_pattern or DEFAULT_FILENAME_PATTERN).strip() or DEFAULT_FILENAME_PATTERN
        try:
            pattern = validate_pattern(pattern)
        except FilenamePatternError:
            pattern = DEFAULT_FILENAME_PATTERN
        output = str(self.output_dir or default_output_dir()).strip() or str(default_output_dir())
        return AppConfig(
            duplex=bool(self.duplex),
            dpi=dpi,
            mode=mode,
            skip_blank=bool(self.skip_blank),
            combine=bool(self.combine),
            output_dir=output,
            device=str(self.device or "").strip(),
            backend=str(self.backend or "auto").strip().lower() or "auto",
            filename_pattern=pattern,
            click_to_scan=bool(self.click_to_scan),
            poll_interval=poll,
            sheet_timeout=timeout,
            list_timeout=list_timeout,
            reconnect_interval=reconnect,
            retry_backoff_max=backoff_max,
            max_retries=retries,
            notifications=bool(self.notifications),
            paused=bool(self.paused),
            blank_coverage=coverage,
        )

    def to_toml(self) -> str:
        cfg = self.normalized()
        lines = [
            "# gnome-auto-scanner configuration",
            "# Preferences can also be edited from the tray menu.",
            "",
            "[scan]",
            f"duplex = {_toml_bool(cfg.duplex)}",
            f"dpi = {cfg.dpi}",
            f'mode = "{cfg.mode}"',
            f"skip_blank = {_toml_bool(cfg.skip_blank)}",
            f"combine = {_toml_bool(cfg.combine)}",
            f'output_dir = "{_escape(cfg.output_dir)}"',
            f'device = "{_escape(cfg.device)}"',
            f'backend = "{_escape(cfg.backend)}"',
            "# Filename placeholders: {timestamp}, {date}, {time}, {seq}, or strftime tokens.",
            f'filename_pattern = "{_escape(cfg.filename_pattern)}"',
            f"poll_interval = {cfg.poll_interval}",
            f"sheet_timeout = {cfg.sheet_timeout}",
            f"list_timeout = {cfg.list_timeout}",
            f"reconnect_interval = {cfg.reconnect_interval}",
            f"retry_backoff_max = {cfg.retry_backoff_max}",
            f"max_retries = {cfg.max_retries}",
            f"blank_coverage = {cfg.blank_coverage}",
            "",
            "[ui]",
            f"notifications = {_toml_bool(cfg.notifications)}",
            f"paused = {_toml_bool(cfg.paused)}",
            "# Left-click the tray icon to scan immediately. Right-click still opens the menu.",
            f"click_to_scan = {_toml_bool(cfg.click_to_scan)}",
            "",
        ]
        return "\n".join(lines)


def _toml_bool(value: bool) -> str:
    return "true" if value else "false"


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _coerce(name: str, value: Any) -> Any:
    defaults = AppConfig()
    current = getattr(defaults, name)
    if isinstance(current, bool):
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    if isinstance(current, int) and not isinstance(current, bool):
        return int(value)
    if isinstance(current, float):
        return float(value)
    return value


def from_mapping(data: dict[str, Any]) -> AppConfig:
    flat: dict[str, Any] = {}
    for section in ("scan", "ui"):
        block = data.get(section)
        if isinstance(block, dict):
            flat.update(block)
    known = {f.name for f in fields(AppConfig)}
    kwargs: dict[str, Any] = {}
    for key, value in flat.items():
        if key in known:
            kwargs[key] = _coerce(key, value)
    return AppConfig(**kwargs).normalized()


def load_config(path: Path | None = None) -> AppConfig:
    target = path or config_file()
    if not target.exists():
        return AppConfig().normalized()
    with target.open("rb") as fh:
        data = tomllib.load(fh)
    if not isinstance(data, dict):
        return AppConfig().normalized()
    return from_mapping(data)


def save_config(config: AppConfig, path: Path | None = None) -> Path:
    target = path or config_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".toml.tmp")
    tmp.write_text(config.normalized().to_toml(), encoding="utf-8")
    tmp.replace(target)
    return target


def ensure_config(path: Path | None = None) -> AppConfig:
    target = path or config_file()
    config_dir().mkdir(parents=True, exist_ok=True)
    if not target.exists():
        cfg = AppConfig().normalized()
        save_config(cfg, target)
        return cfg
    return load_config(target)


def config_as_dict(config: AppConfig) -> dict[str, Any]:
    return asdict(config.normalized())
