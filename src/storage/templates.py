"""Built-in situation templates, read from package data with ``importlib.resources``."""

from __future__ import annotations

import json
from importlib import resources
from importlib.resources.abc import Traversable

from ..domain.template import SituationTemplate
from ..errors import InvalidInput, NotFound
from .paths import validate_slug


def _templates_dir() -> Traversable:
    return resources.files("src").joinpath("templates", "situations")


class TemplateStore:
    """Read-only access to the templates shipped inside the package (decision A30)."""

    def list_templates(self) -> tuple[list[SituationTemplate], list[str]]:
        """Valid templates sorted by slug, plus one warning per skipped file. Never raises."""
        found: list[SituationTemplate] = []
        warnings: list[str] = []
        folder = _templates_dir()
        try:
            entries = sorted((e for e in folder.iterdir() if e.name.endswith(".json")), key=lambda e: e.name)
        except OSError as exc:
            return [], [f"No se pudo leer la carpeta de plantillas: {exc}"]
        for entry in entries:
            try:
                data = json.loads(entry.read_text(encoding="utf-8"))
                template = SituationTemplate.model_validate(data)
                validate_slug(template.slug)
                if f"{template.slug}.json" != entry.name:
                    raise ValueError("el slug no coincide con el nombre del archivo")
            except (OSError, ValueError, InvalidInput) as exc:
                # UnicodeDecodeError, json.JSONDecodeError and pydantic's ValidationError are ValueErrors.
                warnings.append(f"Plantilla ignorada ({entry.name}): {exc}")
                continue
            found.append(template)
        return found, warnings

    def get(self, slug: str) -> SituationTemplate:
        templates, _ = self.list_templates()
        for template in templates:
            if template.slug == slug:
                return template
        raise NotFound(f"No existe la plantilla '{slug}'.")


__all__ = ["TemplateStore"]
