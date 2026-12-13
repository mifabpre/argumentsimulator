"""Display names of the characters of a topic (the name the user typed, never the internal one)."""

from __future__ import annotations

import re
from collections.abc import Iterable

from ...config import load_config
from ...errors import AppError
from ...services import situations as situation_service
from ...services._common import resolve_layout
from ...storage.jsonio import read_json_tolerant
from ...storage.paths import DataLayout
from ...storage.personas import PersonaStore
from ..texts import display_name, is_plain


def agent_names(slug: str) -> dict[str, str]:
    """Display names for the characters of a topic (a missing file falls back to the slug as words)."""
    store = PersonaStore(resolve_layout())
    names: dict[str, str] = {}
    for agent in situation_service.get(slug).agents:
        try:
            names[agent] = store.load(agent).persona.name
        except AppError:
            names[agent] = display_name(agent)
    return names


def persona_name(slug: str) -> str:
    """The display name of one saved character (the slug as words when the file cannot be read)."""
    try:
        return PersonaStore(resolve_layout()).load(slug).persona.name
    except AppError:
        return display_name(slug)


_SKIPPED_PERSONA = re.compile(r"^se omite (?P<stem>.+?)\.json:")


def _skipped_name(stem: str) -> str:
    """The name inside an unreadable character file when it can be read, else the file name as words."""
    path = DataLayout(load_config().data_root).cast_dir / f"{stem}.json"
    data, warning = read_json_tolerant(path)
    if warning is None and isinstance(data, dict) and isinstance(data.get("name"), str) and data["name"].strip():
        return data["name"].strip()
    return display_name(stem)


def plain_warnings(warnings: Iterable[str]) -> list[str]:
    """The warnings of a listing in plain Spanish (the technical text stays in the log and the CLI)."""
    lines: list[str] = []
    for warning in warnings:
        match = _SKIPPED_PERSONA.match(warning)
        if match:
            name = _skipped_name(match.group("stem"))
            lines.append(f"No pude leer un personaje ({name}). Puedes crearlo de nuevo o pedir ayuda.")
        elif warning.startswith("Plantilla ignorada"):
            lines.append("No pude leer uno de los modelos de tema. Se omite.")
        elif is_plain(warning):
            lines.append(warning)
        else:
            lines.append("No pude leer un archivo. Puedes crearlo de nuevo o pedir ayuda.")
    return lines
