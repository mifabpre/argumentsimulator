"""Persistence of the global persona files (``cast/<slug>.json``)."""

from __future__ import annotations

import logging
from pathlib import Path

from pydantic import ValidationError

from ..domain.persona import Persona, PersonaCheck, check_persona
from ..errors import Conflict, InvalidInput, NotFound
from .jsonio import read_json_tolerant, write_json_atomic
from .paths import DataLayout, validate_slug

logger = logging.getLogger(__name__)


class PersonaStore:
    """Reads personas as ``PersonaCheck`` (never writes on load) and saves them atomically."""

    def __init__(self, layout: DataLayout):
        self.layout = layout

    def path(self, slug: str) -> Path:
        return self.layout.cast_file(slug)

    def exists(self, slug: str) -> bool:
        return self.path(slug).is_file()

    def load(self, slug: str) -> PersonaCheck:
        """Load one persona. Raises ``NotFound`` or ``InvalidInput`` (corrupt file)."""
        slug = validate_slug(slug)
        target = self.path(slug)
        if not target.is_file():
            raise NotFound(
                f"El personaje '{slug}' no existe en {self.layout.cast_dir}. "
                "Genéralo con 'cast generate' o créalo con 'cast create'.",
                code="persona_not_found",
                params={"slug": slug},
            )
        check = self._read(target)
        if check.persona.slug != slug:
            raise InvalidInput(
                f"El archivo {target.name} declara el identificador '{check.persona.slug}'; "
                "debe coincidir con el nombre del archivo.",
                code="damaged_file",
                params={"slug": slug},
            )
        return check

    def load_all(self) -> tuple[dict[str, PersonaCheck], list[str]]:
        """Every loadable persona plus warnings for the files that were skipped."""
        found: dict[str, PersonaCheck] = {}
        warnings: list[str] = []
        directory = self.layout.cast_dir
        if not directory.is_dir():
            return found, warnings
        for target in sorted(directory.glob("*.json")):
            try:
                check = self._read(target)
                validate_slug(check.persona.slug)
                if check.persona.slug != target.stem:
                    raise InvalidInput("el identificador no coincide con el nombre del archivo", code="damaged_file")
            except (InvalidInput, ValidationError) as exc:
                warnings.append(f"se omite {target.name}: archivo de personaje no válido ({exc})")
                continue
            found[check.persona.slug] = check
        for warning in warnings:
            logger.warning("cast: %s", warning)
        return found, warnings

    def save(self, persona: Persona, *, overwrite: bool = False) -> Path:
        """Write the persona atomically. Without ``overwrite`` an existing file is a ``Conflict``."""
        target = self.path(persona.slug)
        if target.exists() and not overwrite:
            raise Conflict(f"El personaje '{persona.slug}' ya existe.")
        write_json_atomic(target, persona.model_dump(mode="json"))
        logger.info("persona saved: %s", target)
        return target

    def _read(self, target: Path) -> PersonaCheck:
        data, warning = read_json_tolerant(target)
        if warning is not None:
            raise InvalidInput(warning, code="damaged_file")
        if not isinstance(data, dict):
            raise InvalidInput(f"{target.name} no contiene un objeto JSON de personaje.", code="damaged_file")
        try:
            return check_persona(data)
        except ValidationError as exc:
            raise InvalidInput(f"{target.name} no es un personaje válido: {exc}", code="damaged_file") from exc
