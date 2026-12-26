"""Rotating file logs plus stdout/stderr for journald."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from gnome_auto_scanner.paths import log_file, state_dir

LOGGER_NAME = "gnome_auto_scanner"
_CONFIGURED = False


def setup_logging(path: Path | None = None, level: int = logging.INFO) -> logging.Logger:
    """Configure application logging once. Safe to call from tests with a temp path."""
    global _CONFIGURED
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    logger.propagate = False

    target = path or log_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    state_dir().mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter(
        fmt="%(asctime)s %(levelname)s %(name)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

    if _CONFIGURED:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()

    file_handler = RotatingFileHandler(
        target,
        maxBytes=1_000_000,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(level)

    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setFormatter(formatter)
    stream_handler.setLevel(level)

    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
    _CONFIGURED = True
    return logger


def get_logger() -> logging.Logger:
    return logging.getLogger(LOGGER_NAME)
