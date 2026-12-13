"""File logging for the application. Logs never go to stdout."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .config import AppConfig
from .storage.paths import DataLayout

LOGGER_NAME = "src"
LOG_FILE_NAME = "argsim.log"
_MARK = "_argsim_handler"
_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def reset_logging() -> None:
    """Remove and close every handler installed by ``configure_logging``."""
    logger = logging.getLogger(LOGGER_NAME)
    for handler in list(logger.handlers):
        if getattr(handler, _MARK, False):
            logger.removeHandler(handler)
            handler.close()


def is_configured() -> bool:
    """True when ``configure_logging`` installed a handler that is still attached."""
    logger = logging.getLogger(LOGGER_NAME)
    return any(getattr(handler, _MARK, False) for handler in logger.handlers)


def configure_logging(config: AppConfig, *, stderr: bool = False) -> Path:
    """Install a rotating file handler (1 MB x 3) and return the log file path."""
    reset_logging()
    logs_dir = DataLayout(config.data_root).logs_dir
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / LOG_FILE_NAME

    level = logging.getLevelName(config.log_level.upper())
    if not isinstance(level, int):
        level = logging.INFO

    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    formatter = logging.Formatter(_FORMAT)

    file_handler = RotatingFileHandler(
        log_path, maxBytes=1_000_000, backupCount=3, encoding="utf-8", delay=False
    )
    file_handler.setFormatter(formatter)
    setattr(file_handler, _MARK, True)
    logger.addHandler(file_handler)

    if stderr:
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setFormatter(formatter)
        setattr(stream_handler, _MARK, True)
        logger.addHandler(stream_handler)
    return log_path
