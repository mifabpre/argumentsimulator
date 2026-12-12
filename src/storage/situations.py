"""Persistence of a situation: ``situation.json``, brief, private texts and overrides."""

from __future__ import annotations

import logging
from pathlib import Path

from pydantic import ValidationError

from ..domain._util import utc_now_iso
from ..domain.overrides import OverrideSet
from ..domain.relations import RelationSet
from ..domain.situation import Situation
from ..errors import InvalidInput, NotFound
from .jsonio import read_json_tolerant, write_json_atomic, write_text_atomic
from .paths import DataLayout, validate_slug

logger = logging.getLogger(__name__)


class SituationStore:
    def __init__(self, layout: DataLayout):
        self.layout = layout

    # -- situation.json -------------------------------------------------------

    def exists(self, slug: str) -> bool:
        return self.layout.situation_json(slug).is_file()

    def folder_exists(self, slug: str) -> bool:
        return self.layout.situation_dir(slug).is_dir()

    def list_slugs(self) -> list[str]:
        """Slugs of every migrated situation (folders with a ``situation.json``)."""
        directory = self.layout.situations_dir
        if not directory.is_dir():
            return []
        slugs: list[str] = []
        for child in sorted(directory.iterdir()):
            if not child.is_dir():
                continue
            try:
                validate_slug(child.name)
            except InvalidInput:
                continue
            if (child / "situation.json").is_file():
                slugs.append(child.name)
        return slugs

    def get(self, slug: str) -> Situation:
        slug = validate_slug(slug)
        target = self.layout.situation_json(slug)
        if not target.is_file():
            if self.layout.situation_dir(slug).is_dir():
                raise NotFound(
                    f"La situación '{slug}' tiene el formato antiguo. Ejecuta 'migrate' para actualizarla."
                )
            raise NotFound(f"La situación '{slug}' no existe. Créala con 'situation init'.")
        data, warning = read_json_tolerant(target)
        if warning is not None:
            raise InvalidInput(f"situation.json de '{slug}' está dañado: {warning}")
        try:
            return Situation.model_validate(data)
        except ValidationError as exc:
            raise InvalidInput(f"situation.json de '{slug}' no es válido: {exc}") from exc

    def save(self, situation: Situation) -> Path:
        situation.updated_at = utc_now_iso()
        if not situation.created_at:
            situation.created_at = situation.updated_at
        target = self.layout.situation_json(situation.slug)
        write_json_atomic(target, situation.model_dump(mode="json"))
        return target

    # -- brief and private texts ------------------------------------------------

    def read_brief(self, slug: str) -> str:
        target = self.layout.brief_path(slug)
        return target.read_text(encoding="utf-8").strip() if target.is_file() else ""

    def write_brief(self, slug: str, text: str) -> Path:
        target = self.layout.brief_path(slug)
        write_text_atomic(target, text.strip() + "\n")
        return target

    def read_private(self, slug: str, agent: str) -> str:
        target = self.layout.private_file(slug, agent)
        return target.read_text(encoding="utf-8").strip() if target.is_file() else ""

    def write_private(self, slug: str, agent: str, text: str) -> Path:
        target = self.layout.private_file(slug, agent)
        write_text_atomic(target, text.strip() + "\n")
        return target

    def private_agents(self, slug: str) -> list[str]:
        directory = self.layout.private_dir(slug)
        if not directory.is_dir():
            return []
        return sorted(p.stem for p in directory.glob("*.md"))

    # -- overrides ------------------------------------------------------------------

    def load_overrides(self, slug: str) -> OverrideSet:
        target = self.layout.overrides_path(slug)
        if not target.is_file():
            return OverrideSet()
        data, warning = read_json_tolerant(target)
        if warning is not None:
            raise InvalidInput(f"overrides.json de '{slug}' está dañado: {warning}")
        try:
            return OverrideSet.model_validate(data)
        except ValidationError as exc:
            raise InvalidInput(f"overrides.json de '{slug}' no es válido: {exc}") from exc

    def save_overrides(self, slug: str, overrides: OverrideSet) -> Path:
        """Empty per-agent overrides are dropped before saving."""
        cleaned = overrides.model_copy(
            update={"agents": {k: v for k, v in overrides.agents.items() if not v.empty}}
        )
        target = self.layout.overrides_path(slug)
        write_json_atomic(target, cleaned.model_dump(mode="json"))
        return target

    # -- relations ------------------------------------------------------------------

    def load_relations(self, slug: str) -> RelationSet:
        """The situation's relations. A missing file is an empty set; a damaged one is refused."""
        target = self.layout.relations_path(slug)
        if not target.is_file():
            return RelationSet()
        data, warning = read_json_tolerant(target)
        if warning is not None:
            raise InvalidInput(f"relations.json de '{slug}' está dañado: {warning}")
        try:
            return RelationSet.model_validate(data)
        except ValidationError as exc:
            raise InvalidInput(f"relations.json de '{slug}' no es válido: {exc}") from exc

    def save_relations(self, slug: str, relations: RelationSet) -> Path:
        target = self.layout.relations_path(slug)
        write_json_atomic(target, relations.model_dump(mode="json"))
        return target
