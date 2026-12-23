"""Display names of the characters of a topic (the name the user typed, never the internal one)."""

from __future__ import annotations

import re
from collections.abc import Iterable

from rich.text import Text

from ...config import load_config
from ...errors import AppError
from ...services import situations as situation_service
from ...services._common import resolve_layout
from ...storage.jsonio import read_json_tolerant
from ...storage.paths import DataLayout
from ...storage.personas import PersonaStore
from ..console import agent_style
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


def style_of(topic: str | None, slug: str) -> str:
    """Theme style of a character: its place in the cast of ``topic`` (stable on every screen), else one by name."""
    if topic:
        try:
            agents = situation_service.get(topic).agents
        except AppError:
            agents = []
        if slug in agents:
            return agent_style(agents.index(slug))
    return agent_style(slug)


def named(topic: str | None, slug: str, name: str, note: str = "") -> Text:
    """A character name in its own colour, then ``note`` (a status such as "(falta mirarlo)") in ``pending``."""
    text = Text()
    text.append(name, style=style_of(topic, slug))
    if note:
        text.append(note, style="pending")
    return text


def topic_label(title: str, summary: str, indent: str = "") -> Text:
    """``title · summary`` of a topic: "todo listo" is ``ok``, "te falta..." is ``pending``, an unreadable topic is ``warn``."""
    text = Text(f"{indent}{title} · ")
    if summary == "todo listo":
        style = "ok"
    elif summary.startswith("te falta"):
        style = "pending"
    else:
        style = "warn"
    text.append(summary, style=style)
    return text
