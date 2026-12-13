"""Application configuration, resolved at call time (never at import)."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

DEFAULT_MODEL = "opencode/deepseek-v4-flash"
DEFAULT_LLM_TIMEOUT_S = 300.0
DEFAULT_SERVER_TIMEOUT_S = 60.0
DEFAULT_LOG_LEVEL = "INFO"
DEMO_MODEL = "demo"  # stored as the model of every record produced with --fake

SETTINGS_FILE_NAME = "settings.json"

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


class UserSettings(BaseModel):
    """The user's saved choices (``<data_root>/settings.json``). Never holds a key or a token."""

    model_config = ConfigDict(extra="allow")  # unknown fields survive a load and a save

    schema_version: int = 1
    model: str | None = None
    editor: str | None = None


def settings_path(data_root: Path) -> Path:
    """Where the user settings live: inside the data root."""
    return Path(data_root) / SETTINGS_FILE_NAME


def load_settings(data_root: Path) -> UserSettings:
    """Read the settings file. A missing or damaged file gives the defaults; never raises."""
    path = settings_path(data_root)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return UserSettings()
    except (OSError, UnicodeDecodeError) as exc:
        logger.warning("Cannot read %s (%s); using the defaults.", path, exc)
        return UserSettings()
    try:
        return UserSettings.model_validate(json.loads(text))
    except ValueError as exc:  # JSONDecodeError and pydantic ValidationError are ValueErrors
        logger.warning("Damaged settings file %s (%s); using the defaults.", path, exc)
        return UserSettings()


def save_settings(data_root: Path, settings: UserSettings) -> Path:
    """Write the settings file atomically (unknown fields included) and return its path."""
    from .storage.jsonio import write_json_atomic

    path = settings_path(data_root)
    write_json_atomic(path, settings.model_dump(mode="json"))
    return path


def set_cli_overrides(overrides: Mapping[str, Any] | None) -> None:
    """Remember CLI flags so ``load_config()`` calls anywhere see them."""
    _cli_overrides.clear()
    _cli_overrides.update({k: v for k, v in (overrides or {}).items() if v is not None})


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
