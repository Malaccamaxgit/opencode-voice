"""Rotating daemon log. It records counts, devices, durations and states only."""

from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

from .paths import log_path


def configure_logging(log_file: Path | None = None, debug: bool = False) -> logging.Logger:
    path = log_file or log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("opencode_voice")
    logger.setLevel(logging.DEBUG if debug else logging.INFO)
    logger.handlers.clear()
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    handler = logging.handlers.RotatingFileHandler(
        path,
        maxBytes=1_000_000,
        backupCount=2,
        encoding="utf-8",
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    # pythonw.exe (windowless daemon) has no stderr stream.
    if sys.stderr is not None:
        echo = logging.StreamHandler(sys.stderr)
        echo.setFormatter(formatter)
        logger.addHandler(echo)
    logger.propagate = False
    return logger
