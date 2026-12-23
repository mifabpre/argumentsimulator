"""Persistence of runs: a persona snapshot plus the briefings built from it."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping

from pydantic import ValidationError

from ..domain._util import utc_now_iso
from ..domain.briefing import BriefingSet, Run
from ..domain.persona import Persona, check_persona, persona_hash
from ..domain.relations import RelationSet, relations_hash
from ..errors import InvalidInput, NotFound
from .jsonio import read_json_tolerant, write_json_atomic
from .paths import DataLayout, validate_slug

logger = logging.getLogger(__name__)

_RUN_NUMBER_RE = re.compile(r"^r(\d{3,})$")


class RunStore:
    def __init__(self, layout: DataLayout):
        self.layout = layout

    def list_run_ids(self, situation: str) -> list[str]:
        directory = self.layout.runs_dir(situation)
        if not directory.is_dir():
            return []
        return sorted(p.name for p in directory.iterdir() if p.is_dir())

    def next_run_id(self, situation: str) -> str:
        numbers = [
            int(match.group(1))
            for run_id in self.list_run_ids(situation)
            if (match := _RUN_NUMBER_RE.match(run_id))
        ]
        return f"r{(max(numbers) + 1 if numbers else 1):03d}"

    def create_run(
        self,
        situation: str,
        personas: Mapping[str, Persona],
        reason: str = "initial",
        run_id: str | None = None,
        exist_ok: bool = False,
        relations: RelationSet | None = None,
    ) -> Run:
        """Create a run folder and snapshot ``personas`` into it.

        An existing run is never reused unless ``exist_ok`` is set (only the idempotent
        migration of a half-migrated legacy situation does that).

        ``relations`` (the situation's current set) is filtered to the agents of ``personas``
        and written to ``relations.json`` only when something is active; ``Run.relations_hash``
        records it. The snapshot is never rewritten afterwards.
        """
        chosen = run_id or self.next_run_id(situation)
        folder = self.layout.run_dir(situation, chosen)
        folder.mkdir(parents=True, exist_ok=exist_ok)
        run = Run(run_id=chosen, created_at=utc_now_iso(), reason=reason)  # type: ignore[arg-type]
        for slug, persona in personas.items():
            self._write_snapshot(situation, chosen, slug, persona)
            run.persona_hashes[slug] = persona_hash(persona)
        if relations is not None:
            active = relations.active(personas.keys())
            if active:
                write_json_atomic(
                    self.layout.run_relations_path(situation, chosen), active.model_dump(mode="json")
                )
                run.relations_hash = relations_hash(active, personas.keys())
        write_json_atomic(self.layout.run_json(situation, chosen), run.model_dump(mode="json"))
        logger.info("run created: %s/%s (%d personas)", situation, chosen, len(personas))
        return run

    def load_run(self, situation: str, run_id: str) -> Run:
        target = self.layout.run_json(situation, run_id)
        data, warning = read_json_tolerant(target)
        if warning is not None:
            raise NotFound(f"No se pudo leer la ejecución '{run_id}' de '{situation}': {warning}")
        try:
            return Run.model_validate(data)
        except ValidationError as exc:
            raise InvalidInput(f"run.json de '{run_id}' no es válido: {exc}", code="damaged_file") from exc

    def snapshot_persona(self, situation: str, run_id: str, persona: Persona) -> Run:
        """Add one persona to an existing run's snapshot (used when the cast grew)."""
        run = self.load_run(situation, run_id)
        self._write_snapshot(situation, run_id, persona.slug, persona)
        run.persona_hashes[persona.slug] = persona_hash(persona)
        write_json_atomic(self.layout.run_json(situation, run_id), run.model_dump(mode="json"))
        return run

    def has_snapshot(self, situation: str, run_id: str, agent: str) -> bool:
        return self.layout.run_persona_file(situation, run_id, agent).is_file()

    def load_snapshot(self, situation: str, run_id: str, agent: str) -> Persona:
        target = self.layout.run_persona_file(situation, run_id, validate_slug(agent))
        data, warning = read_json_tolerant(target)
        if warning is not None or not isinstance(data, dict):
            raise NotFound(
                f"No hay instantánea del personaje '{agent}' en la ejecución '{run_id}'."
            )
        try:
            return check_persona(data).persona
        except ValidationError as exc:
            raise InvalidInput(f"La instantánea de '{agent}' no es válida: {exc}") from exc

    def load_briefings(self, situation: str, run_id: str) -> BriefingSet | None:
        """The run's briefings, or ``None`` when none were written yet."""
        target = self.layout.briefings_path(situation, run_id)
        if not target.is_file():
            return None
        data, warning = read_json_tolerant(target)
        if warning is not None:
            raise InvalidInput(f"briefings.json de '{run_id}' está dañado: {warning}", code="damaged_file")
        try:
            return BriefingSet.model_validate(data)
        except ValidationError as exc:
            raise InvalidInput(f"briefings.json de '{run_id}' no es válido: {exc}", code="damaged_file") from exc

    def load_relations(self, situation: str, run_id: str) -> RelationSet:
        """The run's relation snapshot; a run without ``relations.json`` has none."""
        target = self.layout.run_relations_path(situation, run_id)
        if not target.is_file():
            return RelationSet()
        data, warning = read_json_tolerant(target)
        if warning is not None:
            raise InvalidInput(f"relations.json de '{run_id}' está dañado: {warning}", code="damaged_file")
        try:
            return RelationSet.model_validate(data)
        except ValidationError as exc:
            raise InvalidInput(f"relations.json de '{run_id}' no es válido: {exc}", code="damaged_file") from exc

    def save_briefings(self, situation: str, briefing_set: BriefingSet) -> None:
        target = self.layout.briefings_path(situation, briefing_set.run_id)
        write_json_atomic(target, briefing_set.model_dump(mode="json"))

    def _write_snapshot(self, situation: str, run_id: str, slug: str, persona: Persona) -> None:
        target = self.layout.run_persona_file(situation, run_id, slug)
        write_json_atomic(target, persona.model_dump(mode="json"))
