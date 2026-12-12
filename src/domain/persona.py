"""Persona model and the parameter checks that report (never hide) bad values."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ._util import coerce_text
from .stance import fold

DEFAULT_PARAM = 5
PARAM_MIN = 0
PARAM_MAX = 10

# Numeric personality parameters, in display order.
NUMERIC_PARAMS: tuple[str, ...] = ("persuasibility", "assertiveness", "verbosity", "emotionality")
ALL_PARAMS: tuple[str, ...] = (*NUMERIC_PARAMS, "argument_style")

PARAM_LABELS_ES: dict[str, str] = {
    "persuasibility": "persuasibilidad",
    "assertiveness": "asertividad",
    "verbosity": "verbosidad",
    "emotionality": "emocionalidad",
    "argument_style": "estilo argumental",
}

# Keys that do not describe the character and so never make a snapshot "stale".
_HASH_IGNORED = frozenset({"params_reviewed", "updated_at", "migrated_from", "cloned_from"})


class ArgumentStyle(StrEnum):
    LOGICAL = "logical"
    ANECDOTAL = "anecdotal"
    AUTHORITY = "authority"
    ETHICAL = "ethical"


ARGUMENT_STYLE_ES: dict[ArgumentStyle, str] = {
    ArgumentStyle.LOGICAL: "lógico",
    ArgumentStyle.ANECDOTAL: "anecdótico",
    ArgumentStyle.AUTHORITY: "de autoridad",
    ArgumentStyle.ETHICAL: "ético",
}

# Accepted spellings (folded) for an argument style, including the Spanish display names.
_STYLE_ALIASES: dict[str, ArgumentStyle] = {
    "logical": ArgumentStyle.LOGICAL,
    "logico": ArgumentStyle.LOGICAL,
    "anecdotal": ArgumentStyle.ANECDOTAL,
    "anecdotico": ArgumentStyle.ANECDOTAL,
    "authority": ArgumentStyle.AUTHORITY,
    "autoridad": ArgumentStyle.AUTHORITY,
    "de autoridad": ArgumentStyle.AUTHORITY,
    "ethical": ArgumentStyle.ETHICAL,
    "etico": ArgumentStyle.ETHICAL,
}


def display_argument_style(style: ArgumentStyle | str) -> str:
    try:
        return ARGUMENT_STYLE_ES[ArgumentStyle(style)]
    except ValueError:
        return str(style)


class Persona(BaseModel):
    """A debate participant. Unknown fields are preserved on load + save."""

    model_config = ConfigDict(extra="allow")

    slug: str
    name: str
    archetype: str
    description: str = ""
    values: list[str] = Field(default_factory=list)
    speaking_style: str = ""
    red_lines: list[str] = Field(default_factory=list)
    background: str = ""
    persuasibility: int = Field(default=DEFAULT_PARAM, ge=PARAM_MIN, le=PARAM_MAX)
    assertiveness: int = Field(default=DEFAULT_PARAM, ge=PARAM_MIN, le=PARAM_MAX)
    verbosity: int = Field(default=DEFAULT_PARAM, ge=PARAM_MIN, le=PARAM_MAX)
    emotionality: int = Field(default=DEFAULT_PARAM, ge=PARAM_MIN, le=PARAM_MAX)
    argument_style: ArgumentStyle = ArgumentStyle.LOGICAL
    params_reviewed: bool = False
    updated_at: str = ""
    cloned_from: str = ""

    @field_validator(
        "slug", "name", "archetype", "description", "speaking_style", "background", mode="before"
    )
    @classmethod
    def _clean_text(cls, value: Any) -> Any:
        return coerce_text(value)

    @field_validator("values", "red_lines", mode="before")
    @classmethod
    def _clean_list(cls, value: Any) -> Any:
        if value is None:
            return []
        if isinstance(value, str):
            parts = [part.strip() for part in re.split(r"[;\n]", value)]
            return [part for part in parts if part]
        if isinstance(value, (list, tuple)):
            return [coerce_text(item) for item in value if coerce_text(item)]
        return [coerce_text(value)]

    @field_validator(*NUMERIC_PARAMS, mode="before")
    @classmethod
    def _strict_int(cls, value: Any) -> Any:
        # Out-of-range or non-numeric values are rejected, never silently substituted.
        if isinstance(value, bool):
            raise ValueError("debe ser un número entero")
        if isinstance(value, float):
            if not value.is_integer():
                raise ValueError("debe ser un número entero")
            return int(value)
        return value


@dataclass(frozen=True)
class PersonaIssue:
    """One problem found in a persona parameter."""

    field: str
    raw_value: Any
    applied_value: Any
    message_es: str
    severity: Literal["warning", "error"] = "warning"


@dataclass
class PersonaCheck:
    """A persona with runtime-safe values plus everything that was wrong in the source."""

    persona: Persona
    issues: list[PersonaIssue] = field(default_factory=list)
    defaulted_fields: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)  # the source values, as received

    @property
    def clean(self) -> bool:
        """True when nothing was defaulted, clamped or invalid."""
        return not self.issues and not self.defaulted_fields


def _check_numeric(name: str, value: Any) -> tuple[int, PersonaIssue | None]:
    label = PARAM_LABELS_ES[name]
    default_msg = (
        f"{label}: {value!r} no es un número entero entre {PARAM_MIN} y {PARAM_MAX}; "
        f"se usaría {DEFAULT_PARAM}. Corrígelo antes de guardar."
    )
    number: float | None = None
    if isinstance(value, bool) or value is None:
        number = None
    elif isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            number = None
    if number is None or number != number or number in (float("inf"), float("-inf")):
        return DEFAULT_PARAM, PersonaIssue(name, value, DEFAULT_PARAM, default_msg)

    rounded = int(round(number))
    applied = max(PARAM_MIN, min(PARAM_MAX, rounded))
    if applied == number:
        return applied, None
    if rounded != number and PARAM_MIN <= rounded <= PARAM_MAX:
        message = (
            f"{label}: {value!r} no es un número entero; se usaría {applied}. "
            "Corrígelo antes de guardar."
        )
    else:
        message = (
            f"{label}: {value!r} está fuera del rango {PARAM_MIN}-{PARAM_MAX}; "
            f"se usaría {applied}. Corrígelo antes de guardar."
        )
    return applied, PersonaIssue(name, value, applied, message)


def parse_argument_style(value: Any) -> ArgumentStyle | None:
    """Read an argument style (English token or Spanish display name); ``None`` if unknown."""
    return _STYLE_ALIASES.get(fold(value)) if isinstance(value, str) else None


def _check_style(value: Any) -> tuple[ArgumentStyle, PersonaIssue | None]:
    style = parse_argument_style(value)
    if style is not None:
        return style, None
    options = ", ".join(s.value for s in ArgumentStyle)
    return ArgumentStyle.LOGICAL, PersonaIssue(
        "argument_style",
        value,
        ArgumentStyle.LOGICAL.value,
        f"{PARAM_LABELS_ES['argument_style']}: {value!r} no es válido (opciones: {options}); "
        f"se usaría {ArgumentStyle.LOGICAL.value}. Corrígelo antes de guardar.",
    )


def check_persona(raw: Mapping[str, Any]) -> PersonaCheck:
    """Build a runtime-safe persona from a raw dict and report every parameter problem.

    - missing parameter -> default, listed in ``defaulted_fields``, ``params_reviewed=False``;
    - invalid or out-of-range parameter -> clamped/defaulted for runtime use plus a
      ``PersonaIssue``, ``params_reviewed=False``;
    - all five parameters valid and no ``params_reviewed`` key -> ``params_reviewed=True``;
    - ``params_reviewed: false`` in the source stays false until saved through the review flow.

    Nothing is written anywhere. Missing slug/name/archetype raise pydantic's ``ValidationError``.
    """
    data: dict[str, Any] = dict(raw)
    issues: list[PersonaIssue] = []
    defaulted: list[str] = []

    for name in NUMERIC_PARAMS:
        if name not in data or data[name] is None:
            data[name] = DEFAULT_PARAM
            defaulted.append(name)
            continue
        applied, issue = _check_numeric(name, data[name])
        data[name] = applied
        if issue is not None:
            issues.append(issue)

    if "argument_style" not in data or data["argument_style"] is None:
        data["argument_style"] = ArgumentStyle.LOGICAL
        defaulted.append("argument_style")
    else:
        style, issue = _check_style(data["argument_style"])
        data["argument_style"] = style
        if issue is not None:
            issues.append(issue)

    declared = data.get("params_reviewed")
    if issues or defaulted:
        reviewed = False
    elif "params_reviewed" in data:
        reviewed = declared is True
    else:
        reviewed = True
    data["params_reviewed"] = reviewed

    return PersonaCheck(
        persona=Persona.model_validate(data),
        issues=issues,
        defaulted_fields=defaulted,
        raw=dict(raw),
    )


def persona_hash(persona: Persona) -> str:
    """Stable fingerprint of what defines the character (ignores review bookkeeping)."""
    payload = {
        key: value
        for key, value in persona.model_dump(mode="json").items()
        if key not in _HASH_IGNORED
    }
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
