"""Additive, idempotent migration of the legacy (v1) data layout.

A legacy situation is a folder without ``situation.json``. Migration writes the new files
next to the old ones and never deletes or rewrites ``opinions.json``, ``brief.md``,
``private/`` or ``debates/``. The legacy personas embedded in ``opinions.json`` become the
snapshot of run ``r000-legacy`` (they lack the newer parameters, so they are marked as not
reviewed); the current files in ``cast/`` are deliberately NOT used for that snapshot.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from ..domain._util import coerce_text, utc_now_iso
from ..domain.briefing import Briefing, BriefingSet, FieldSource
from ..domain.persona import Persona, check_persona
from ..domain.situation import Situation
from ..domain.stance import parse_confidence, try_normalize_stance
from ..errors import InvalidInput
from .jsonio import read_json_tolerant, write_json_atomic
from .paths import DataLayout, validate_slug
from .runs import RunStore

logger = logging.getLogger(__name__)

LEGACY_RUN_ID = "r000-legacy"
FAILED_MARKER = "[briefing failed:"


@dataclass
class SituationMigration:
    slug: str
    files: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class MigrationReport:
    dry_run: bool
    migrated: list[SituationMigration] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def pending(self) -> bool:
        return bool(self.migrated)


def _read_legacy_briefings(
    folder: Path, notes: list[str]
) -> tuple[dict[str, Persona], dict[str, Briefing]]:
    """Personas and briefings embedded in a legacy ``opinions.json`` (empty when unreadable)."""
    personas: dict[str, Persona] = {}
    briefings: dict[str, Briefing] = {}
    target = folder / "opinions.json"
    if not target.is_file():
        return personas, briefings
    data, warning = read_json_tolerant(target)
    if warning is not None or not isinstance(data, list):
        notes.append(f"opinions.json no se pudo leer; no se crea la ejecución antigua ({warning or 'formato'})")
        return personas, briefings
    stamp = utc_now_iso()
    for index, item in enumerate(data):
        raw_persona = item.get("persona") if isinstance(item, dict) else None
        if not isinstance(raw_persona, dict):
            notes.append(f"entrada {index + 1} de opinions.json omitida (sin personaje)")
            continue
        try:
            check = check_persona(raw_persona)
            slug = validate_slug(check.persona.slug)
        except (ValidationError, InvalidInput):
            notes.append(f"entrada {index + 1} de opinions.json omitida (personaje no válido)")
            continue
        if slug in personas:
            continue
        persona = Persona.model_validate(
            {**check.persona.model_dump(mode="json"), "migrated_from": "opinions.json"}
        )
        personas[slug] = persona

        opinion = coerce_text(item.get("opinion"))
        stance = try_normalize_stance(item.get("initial_stance"))
        confidence = parse_confidence(item.get("initial_confidence"))
        failed = opinion.startswith(FAILED_MARKER) or stance is None or confidence is None
        if failed:
            briefings[slug] = Briefing(
                agent=slug,
                status="failed",
                error=opinion or "briefing antiguo sin postura reconocible",
                generated_at=stamp,
            )
        else:
            briefings[slug] = Briefing(
                agent=slug,
                opinion=opinion,
                initial_stance=stance,
                initial_confidence=confidence,
                sources={
                    "opinion": FieldSource.LLM,
                    "stance": FieldSource.LLM,
                    "confidence": FieldSource.LLM,
                },
                status="ok",
                reviewed=False,
                generated_at=stamp,
            )
    return personas, briefings


def migrate_legacy(layout: DataLayout, dry_run: bool = False, only: str | None = None) -> MigrationReport:
    """Migrate every legacy situation (or only ``only``). Idempotent: migrated situations are skipped."""
    report = MigrationReport(dry_run=dry_run)
    directory = layout.situations_dir
    if not directory.is_dir():
        return report
    runs = RunStore(layout)

    for folder in sorted(p for p in directory.iterdir() if p.is_dir()):
        try:
            slug = validate_slug(folder.name)
        except InvalidInput:
            report.warnings.append(f"se omite la carpeta '{folder.name}': nombre no válido (no se renombra)")
            continue
        if (folder / "situation.json").is_file():
            continue
        if only is not None and slug != only:
            continue

        item = SituationMigration(slug=slug)
        personas, briefings = _read_legacy_briefings(folder, item.notes)
        private_stems = (
            sorted(p.stem for p in (folder / "private").glob("*.md"))
            if (folder / "private").is_dir()
            else []
        )
        valid_stems: list[str] = []
        for stem in private_stems:
            try:
                valid_stems.append(validate_slug(stem))
            except InvalidInput:
                item.notes.append(f"private/{stem}.md omitido: nombre de agente no válido")
        agents = sorted({*valid_stems, *personas})
        run_id = LEGACY_RUN_ID if personas else None

        if run_id is not None:
            base = f"runs/{run_id}"
            item.files += [f"{base}/run.json", f"{base}/briefings.json"]
            item.files += [f"{base}/personas/{agent}.json" for agent in sorted(personas)]
        item.files.append("situation.json")
        report.migrated.append(item)
        if dry_run:
            continue

        if run_id is not None:
            runs.create_run(slug, personas, reason="legacy", run_id=run_id, exist_ok=True)
            runs.save_briefings(slug, BriefingSet(run_id=run_id, briefings=briefings))
        situation = Situation(
            slug=slug,
            title=slug,
            agents=agents,
            current_run_id=run_id,
            migrated_from="legacy",
        )
        situation.created_at = situation.updated_at = utc_now_iso()
        write_json_atomic(layout.situation_json(slug), situation.model_dump(mode="json"))
        for relative in item.files:
            logger.info("migration wrote %s/%s", slug, relative)

    return report
