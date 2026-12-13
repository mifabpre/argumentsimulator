"""Storage of the user settings (``<data_root>/settings.json``).

A load keeps every unknown key and every valid field of a partly damaged file, so a later
save never destroys them. The file never holds a key, a token or a password.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from .jsonio import write_json_atomic
from .paths import DataLayout

SETTINGS_FILE_NAME = "settings.json"

logger = logging.getLogger(__name__)


class UserSettings(BaseModel):
    """The user's saved choices (``<data_root>/settings.json``). Never holds a key or a token."""

    model_config = ConfigDict(extra="allow")  # unknown fields survive a load and a save

    schema_version: int = 1
    model: str | None = None
    editor: str | None = None
    setup_done_at: str = ""  # set when the model setup assistant finished
    setup_skipped_at: str = ""  # set when the installer chose "Saltar"
    start_check: bool = True  # False: do not check the model in the background at each start


def settings_path(data_root: Path) -> Path:
    """Where the user settings live: inside the data root."""
    return Path(data_root) / SETTINGS_FILE_NAME


def _valid_fields(data: dict[str, Any], path: Path) -> dict[str, Any]:
    """Keep every unknown key and every known field whose value has the right type.

    A field with a wrong type is dropped (it falls back to its default). The rest of the
    file survives, so a later save never destroys a valid or an unknown field.
    """
    kept: dict[str, Any] = {}
    for name, value in data.items():
        field = UserSettings.model_fields.get(name)
        if field is None:
            kept[name] = value
            continue
        try:
            TypeAdapter(field.annotation).validate_python(value)
        except ValidationError as exc:
            logger.warning("Ignoring the setting %r in %s (%s).", name, path, exc.errors()[0]["msg"])
            continue
        kept[name] = value
    return kept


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
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("the top level is not an object")
        return UserSettings.model_validate(_valid_fields(data, path))
    except ValueError as exc:  # JSONDecodeError and pydantic ValidationError are ValueErrors
        logger.warning("Damaged settings file %s (%s); using the defaults.", path, exc)
        return UserSettings()


def save_settings(data_root: Path, settings: UserSettings) -> Path:
    """Write the settings file atomically (unknown fields included) and return its path."""
    path = settings_path(data_root)
    write_json_atomic(path, settings.model_dump(mode="json"))
    return path


class SettingsStore:
    """Reads and writes the settings of one data root."""

    def __init__(self, layout: DataLayout):
        self._layout = layout

    @property
    def path(self) -> Path:
        return settings_path(self._layout.root)

    def load(self) -> UserSettings:
        return load_settings(self._layout.root)

    def save(self, settings: UserSettings) -> Path:
        return save_settings(self._layout.root, settings)
