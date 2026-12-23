"""Slug handling and path-safe joins for every file the application touches."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from ..errors import InvalidInput

MAX_SLUG_LENGTH = 64
_SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
_RESERVED = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{n}" for n in range(1, 10)}
    | {f"lpt{n}" for n in range(1, 10)}
)


def slugify(text: str) -> str:
    """Fold ``text`` to a lowercase ASCII kebab-case slug (max 64 characters)."""
    decomposed = unicodedata.normalize("NFKD", str(text))
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_only.lower()).strip("-")
    slug = slug[:MAX_SLUG_LENGTH].strip("-")
    if not slug:
        raise InvalidInput("El nombre no contiene ningún carácter válido (letras o números).", code="invalid_slug")
    return slug


def slug_from_input(raw: str) -> str:
    """Turn a typed name into a valid slug. Path-like input is rejected, not folded."""
    text = str(raw).strip()
    if any(ch in text for ch in "/\\:") or ".." in text:
        raise InvalidInput(f"Nombre no válido: {raw!r}. No puede contener '/', '\\', ':' ni '..'.", code="invalid_slug")
    return validate_slug(slugify(text))


def validate_slug(value: str) -> str:
    """Return ``value`` when it is a safe slug, else raise ``InvalidInput``."""
    if not isinstance(value, str) or not _SLUG_RE.fullmatch(value):
        raise InvalidInput(
            f"Identificador no válido: {value!r}. Usa solo minúsculas, números y guiones "
            f"(entre 1 y {MAX_SLUG_LENGTH} caracteres, sin barras ni '..').",
            code="invalid_slug",
        )
    if value in _RESERVED:
        raise InvalidInput(
            f"Identificador no válido: '{value}' es un nombre reservado del sistema.", code="invalid_slug"
        )
    return value


_RUN_ID_RE = re.compile(r"^r\d{3,}(?:-legacy)?$")
_DEBATE_ID_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z-]{0,79}$")


def validate_run_id(value: str) -> str:
    """Return ``value`` when it is a run id such as ``r001`` or ``r000-legacy``."""
    if not isinstance(value, str) or not _RUN_ID_RE.fullmatch(value):
        raise InvalidInput(f"Identificador de ejecución no válido: {value!r}.", code="invalid_slug")
    return value


def validate_debate_id(value: str) -> str:
    """Return ``value`` when it is a safe debate id."""
    if not isinstance(value, str) or not _DEBATE_ID_RE.fullmatch(value):
        raise InvalidInput(f"Identificador de debate no válido: {value!r}.", code="invalid_slug")
    return value


def safe_join(root: Path, *parts: str) -> Path:
    """Join ``parts`` under ``root`` and refuse any result that escapes it."""
    base = Path(root).resolve()
    candidate = base.joinpath(*parts).resolve()
    if not candidate.is_relative_to(base):
        raise InvalidInput("La ruta solicitada queda fuera de la carpeta de datos.")
    return candidate


@dataclass(frozen=True)
class DataLayout:
    """Every directory of the data root, built through ``safe_join``."""

    root: Path

    @property
    def cast_dir(self) -> Path:
        return safe_join(self.root, "cast")

    @property
    def situations_dir(self) -> Path:
        return safe_join(self.root, "situations")

    @property
    def debates_dir(self) -> Path:
        return safe_join(self.root, "debates")

    @property
    def logs_dir(self) -> Path:
        return safe_join(self.root, "logs")

    @property
    def tmp_dir(self) -> Path:
        return safe_join(self.root, "tmp")

    @property
    def interviews_dir(self) -> Path:
        return safe_join(self.root, "interviews")

    def interview_file(self, persona: str, interview_id: str) -> Path:
        return safe_join(
            self.interviews_dir, validate_slug(persona), f"{validate_debate_id(interview_id)}.json"
        )

    def situation_dir(self, slug: str) -> Path:
        return safe_join(self.situations_dir, validate_slug(slug))

    def private_dir(self, situation: str) -> Path:
        return safe_join(self.situation_dir(situation), "private")

    def private_file(self, situation: str, agent: str) -> Path:
        return safe_join(self.private_dir(situation), f"{validate_slug(agent)}.md")

    def brief_path(self, situation: str) -> Path:
        return safe_join(self.situation_dir(situation), "brief.md")

    def opinions_path(self, situation: str) -> Path:
        return safe_join(self.situation_dir(situation), "opinions.json")

    def cast_file(self, slug: str) -> Path:
        return safe_join(self.cast_dir, f"{validate_slug(slug)}.json")

    # -- schema v2 layout ---------------------------------------------------

    def situation_json(self, situation: str) -> Path:
        return safe_join(self.situation_dir(situation), "situation.json")

    def overrides_path(self, situation: str) -> Path:
        return safe_join(self.situation_dir(situation), "overrides.json")

    def relations_path(self, situation: str) -> Path:
        return safe_join(self.situation_dir(situation), "relations.json")

    def runs_dir(self, situation: str) -> Path:
        return safe_join(self.situation_dir(situation), "runs")

    def run_dir(self, situation: str, run_id: str) -> Path:
        return safe_join(self.runs_dir(situation), validate_run_id(run_id))

    def run_json(self, situation: str, run_id: str) -> Path:
        return safe_join(self.run_dir(situation, run_id), "run.json")

    def run_personas_dir(self, situation: str, run_id: str) -> Path:
        return safe_join(self.run_dir(situation, run_id), "personas")

    def run_persona_file(self, situation: str, run_id: str, agent: str) -> Path:
        return safe_join(self.run_personas_dir(situation, run_id), f"{validate_slug(agent)}.json")

    def run_relations_path(self, situation: str, run_id: str) -> Path:
        return safe_join(self.run_dir(situation, run_id), "relations.json")

    def briefings_path(self, situation: str, run_id: str) -> Path:
        return safe_join(self.run_dir(situation, run_id), "briefings.json")

    def situation_debates_dir(self, situation: str) -> Path:
        return safe_join(self.situation_dir(situation), "debates")

    def debate_file(self, situation: str, debate_id: str) -> Path:
        return safe_join(self.situation_debates_dir(situation), f"{validate_debate_id(debate_id)}.json")

    def debate_events_file(self, situation: str, debate_id: str) -> Path:
        return safe_join(
            self.situation_debates_dir(situation), f"{validate_debate_id(debate_id)}.events.jsonl"
        )

    def debate_llm_file(self, situation: str, debate_id: str) -> Path:
        return safe_join(
            self.situation_debates_dir(situation), f"{validate_debate_id(debate_id)}.llm.jsonl"
        )
