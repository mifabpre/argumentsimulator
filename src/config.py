"""Application configuration, resolved at call time (never at import)."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from .storage.settings import (  # noqa: F401 (re-exported for the callers of ``config``)
    SETTINGS_FILE_NAME,
    UserSettings,
    load_settings,
    save_settings,
    settings_path,
)

DEFAULT_MODEL = "opencode-go/deepseek-v4.1-flash"
DEFAULT_LLM_TIMEOUT_S = 300.0
DEFAULT_SERVER_TIMEOUT_S = 60.0
DEFAULT_LOG_LEVEL = "INFO"
DEMO_MODEL = "demo"  # stored as the model of every record produced with --fake

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parent.parent

# Process-wide overrides set once by the CLI entry point (``--data-root`` ...).
_cli_overrides: dict[str, Any] = {}


class AppConfig(BaseModel):
    """Resolved settings for one run of the application."""

    model_config = ConfigDict(frozen=True)

    data_root: Path = _REPO_ROOT
    model: str = DEFAULT_MODEL
    llm_timeout_s: float = DEFAULT_LLM_TIMEOUT_S
    server_timeout_s: float = DEFAULT_SERVER_TIMEOUT_S
    log_level: str = DEFAULT_LOG_LEVEL
    editor: str | None = None
    demo: bool = False  # --fake: every LLM call is simulated; nothing real is involved


def set_cli_overrides(overrides: Mapping[str, Any] | None) -> None:
    """Remember CLI flags so ``load_config()`` calls anywhere see them."""
    _cli_overrides.clear()
    _cli_overrides.update({k: v for k, v in (overrides or {}).items() if v is not None})


def enable_demo() -> None:
    """Turn the demo mode on for this process and keep the other CLI overrides."""
    _cli_overrides["demo"] = True


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def load_config(cli_overrides: Mapping[str, Any] | None = None) -> AppConfig:
    """Resolve the configuration: CLI flag > environment variable > ``settings.json`` > default."""
    flags: dict[str, Any] = dict(_cli_overrides)
    flags.update({k: v for k, v in (cli_overrides or {}).items() if v is not None})

    data_root = flags.get("data_root") or os.environ.get("ARGSIM_HOME") or _REPO_ROOT
    demo = bool(flags.get("demo"))
    settings = load_settings(Path(data_root))
    model = DEMO_MODEL if demo else (
        flags.get("model") or os.environ.get("OPENCODE_MODEL") or settings.model or DEFAULT_MODEL
    )
    log_level = flags.get("log_level") or os.environ.get("ARGSIM_LOG_LEVEL") or DEFAULT_LOG_LEVEL
    editor = (
        flags.get("editor")
        or os.environ.get("ARGSIM_EDITOR")
        or settings.editor
        or os.environ.get("VISUAL")
        or os.environ.get("EDITOR")
        or ("notepad.exe" if os.name == "nt" else None)
    )
    return AppConfig(
        data_root=Path(data_root),
        model=str(model),
        llm_timeout_s=_env_float("ARGSIM_LLM_TIMEOUT", DEFAULT_LLM_TIMEOUT_S),
        server_timeout_s=DEFAULT_SERVER_TIMEOUT_S,
        log_level=str(log_level).upper(),
        editor=editor,
        demo=demo,
    )
