"""Persistence of a situation: ``situation.json``, brief, private texts and overrides."""

from __future__ import annotations

import logging
import os
import shutil
import uuid
from pathlib import Path

from pydantic import ValidationError

from ..domain._util import utc_now_iso
from ..domain.overrides import OverrideSet
from ..domain.relations import RelationSet
from ..domain.situation import Situation
from ..errors import Conflict, InvalidInput, NotFound
from .jsonio import read_json_tolerant, write_json_atomic, write_text_atomic
from .paths import DataLayout, safe_join, validate_slug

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
                    f"La situación '{slug}' tiene el formato antiguo. Ejecuta 'migrate' para actualizarla.",
                    code="legacy_situation",
                    params={"slug": slug},
                )
            raise NotFound(
                f"La situación '{slug}' no existe. Créala con 'situation init'.",
                code="situation_not_found",
                params={"slug": slug},
            )
        data, warning = read_json_tolerant(target)
        if warning is not None:
            raise InvalidInput(f"situation.json de '{slug}' está dañado: {warning}", code="damaged_file", params={"slug": slug})
        try:
            return Situation.model_validate(data)
        except ValidationError as exc:
            raise InvalidInput(
                f"situation.json de '{slug}' no es válido: {exc}", code="damaged_file", params={"slug": slug}
            ) from exc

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
            raise InvalidInput(f"overrides.json de '{slug}' está dañado: {warning}", code="damaged_file", params={"slug": slug})
        try:
            return OverrideSet.model_validate(data)
        except ValidationError as exc:
            raise InvalidInput(
                f"overrides.json de '{slug}' no es válido: {exc}", code="damaged_file", params={"slug": slug}
            ) from exc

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
            raise InvalidInput(f"relations.json de '{slug}' está dañado: {warning}", code="damaged_file", params={"slug": slug})
        try:
            return RelationSet.model_validate(data)
        except ValidationError as exc:
            raise InvalidInput(
                f"relations.json de '{slug}' no es válido: {exc}", code="damaged_file", params={"slug": slug}
            ) from exc

    def save_relations(self, slug: str, relations: RelationSet) -> Path:
        target = self.layout.relations_path(slug)
        write_json_atomic(target, relations.model_dump(mode="json"))
        return target

    # -- duplicate ------------------------------------------------------------------

    def copy_situation(
        self, source: str, target: str, situation: Situation, brief: str | None = None
    ) -> Path:
        """Copy the user-authored files of ``source`` into a new situation ``target``.

        The copy is built in ``<data_root>/tmp/dup-<hex>/`` and moved into place with one
        ``os.replace``, so ``situations/`` never holds a partial copy. Copied as they are:
        ``private/*.md``, ``overrides.json`` and ``relations.json``. ``situation.json`` is
        written from ``situation``. The brief is ``brief`` when given, else the source file.
        Never copied: ``runs/``, ``debates/`` and ``opinions.json``. The source is only read.
        An existing ``target`` is a ``Conflict``; nothing is overwritten.
        """
        source = validate_slug(source)
        target = validate_slug(target)
        layout = self.layout
        source_dir = layout.situation_dir(source)
        destination = layout.situation_dir(target)
        if not source_dir.is_dir():
            raise NotFound(f"La situación '{source}' no existe.")
        if destination.exists():
            if destination.is_dir() and not any(destination.iterdir()):
                destination.rmdir()  # an empty leftover folder is not a situation
            else:
                raise Conflict(f"La situación '{target}' ya existe.")

        staging = safe_join(layout.tmp_dir, f"dup-{uuid.uuid4().hex}")
        staging.mkdir(parents=True)
        try:
            write_json_atomic(staging / "situation.json", situation.model_dump(mode="json"))
            if brief is not None:
                write_text_atomic(staging / "brief.md", brief.strip() + "\n")
            elif layout.brief_path(source).is_file():
                shutil.copyfile(layout.brief_path(source), staging / "brief.md")
            for name in ("overrides.json", "relations.json"):
                original = safe_join(source_dir, name)
                if original.is_file():
                    shutil.copyfile(original, staging / name)
            private_dir = layout.private_dir(source)
            if private_dir.is_dir():
                (staging / "private").mkdir()
                for original in sorted(private_dir.glob("*.md")):
                    # safe_join resolves symlinks: one that points outside is refused (InvalidInput)
                    safe_original = safe_join(private_dir, original.name)
                    if safe_original.is_file():
                        shutil.copyfile(safe_original, safe_join(staging / "private", original.name))
            layout.situations_dir.mkdir(parents=True, exist_ok=True)
            os.replace(staging, destination)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            try:
                layout.tmp_dir.rmdir()  # only succeeds when empty
            except OSError:
                pass
            raise
        try:
            layout.tmp_dir.rmdir()
        except OSError:
            pass
        return destination
