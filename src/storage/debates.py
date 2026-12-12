"""Persistence of debates.

v2: ``situations/<slug>/debates/<id>.json`` (the record, rewritten atomically after every
turn), ``<id>.events.jsonl`` (append-only event log) and ``<id>.llm.jsonl`` (audit log of
every prompt and reply). Legacy v1 transcripts in ``debates/`` are read-only.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..domain.debate import DebateRecord
from ..domain.events import Event
from ..domain.legacy import LegacyDebateRecord
from ..errors import InvalidInput, NotFound
from .jsonio import append_jsonl, read_json_tolerant, write_json_atomic
from .paths import DataLayout, validate_slug

logger = logging.getLogger(__name__)


class DebateStore:
    def __init__(self, layout: DataLayout):
        self.layout = layout

    # -- v2 records ---------------------------------------------------------------

    def new_debate_id(self, situation: str, demo: bool = False) -> str:
        """``<UTC %Y%m%dT%H%M%S%fZ>-<4 hex>`` (``-demo-<4 hex>`` for --fake); never an existing id."""
        while True:
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            candidate = f"{stamp}-{'demo-' if demo else ''}{secrets.token_hex(2)}"
            if not self.layout.debate_file(situation, candidate).exists():
                return candidate

    def save(self, record: DebateRecord) -> Path:
        target = self.layout.debate_file(record.situation_slug, record.debate_id)
        write_json_atomic(target, record.model_dump(mode="json"))
        return target

    def load(self, situation: str, debate_id: str) -> DebateRecord:
        target = self.layout.debate_file(situation, debate_id)
        data, warning = read_json_tolerant(target)
        if warning is not None:
            raise NotFound(f"No se pudo leer el debate '{debate_id}': {warning}")
        try:
            return DebateRecord.model_validate(data)
        except ValidationError as exc:
            raise NotFound(f"El debate '{debate_id}' no tiene el formato esperado: {exc}") from exc

    def list_records(self, situation: str) -> list[DebateRecord]:
        """Every readable v2 record of a situation, oldest first. Unreadable files are skipped."""
        directory = self.layout.situation_debates_dir(situation)
        if not directory.is_dir():
            return []
        records: list[DebateRecord] = []
        for target in sorted(directory.glob("*.json")):
            data, warning = read_json_tolerant(target)
            if warning is not None or not isinstance(data, dict) or data.get("schema_version") != 2:
                logger.warning("skipping unreadable or non-v2 debate file %s", target.name)
                continue
            try:
                records.append(DebateRecord.model_validate(data))
            except ValidationError as exc:
                logger.warning("skipping invalid debate record %s: %s", target.name, exc)
        records.sort(key=lambda record: (record.created_at, record.debate_id))
        return records

    # -- logs ------------------------------------------------------------------------

    def append_event(self, situation: str, debate_id: str, event: Event) -> None:
        append_jsonl(self.layout.debate_events_file(situation, debate_id), event.model_dump(mode="json"))

    def append_llm(self, situation: str, debate_id: str, entry: dict[str, Any]) -> None:
        append_jsonl(self.layout.debate_llm_file(situation, debate_id), entry)

    def load_events(self, situation: str, debate_id: str) -> list[Event]:
        """The event log in order; a damaged line is skipped with a warning."""
        target = self.layout.debate_events_file(situation, debate_id)
        if not target.is_file():
            return []
        events: list[Event] = []
        for number, line in enumerate(target.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                events.append(Event.model_validate(json.loads(line)))
            except (ValueError, ValidationError) as exc:
                logger.warning("skipping bad event line %d in %s: %s", number, target.name, exc)
        return events

    # -- legacy v1 transcripts (read-only) ------------------------------------------------

    def legacy_files(self) -> list[Path]:
        """Every loadable v1 record in ``debates/``, oldest first. Corrupt files are skipped."""
        directory = self.layout.debates_dir
        if not directory.is_dir():
            return []
        return [p for p in sorted(directory.glob("*.json")) if self._legacy_loadable(p)]

    def load_legacy(self, path: Path) -> LegacyDebateRecord:
        return LegacyDebateRecord.model_validate_json(Path(path).read_text(encoding="utf-8"))

    def find_latest_legacy(self, situation: str) -> Path | None:
        """Newest loadable v1 record of exactly this situation (``a`` never matches ``a_b_...``)."""
        pattern = re.compile(
            rf"^{re.escape(validate_slug(situation))}_\d{{8}}T\d{{6}}\d{{0,6}}Z(?:-[0-9a-f]+)?\.json$"
        )
        directory = self.layout.debates_dir
        if not directory.is_dir():
            return None
        matches = sorted(p for p in directory.glob("*.json") if pattern.match(p.name))
        for candidate in reversed(matches):
            if self._legacy_loadable(candidate):
                return candidate
        return None

    def resolve_replay_path(self, raw: str) -> Path:
        """Resolve a user-given replay path, allowing only saved debate files.

        Accepted: ``<data_root>/debates/*.json`` and ``<data_root>/situations/<slug>/debates/*.json``.
        A bare file name is looked up in ``debates/``. Anything else raises ``InvalidInput``
        WITHOUT reading the file.
        """
        given = Path(raw)
        candidate = given.resolve()
        if not given.is_absolute() and not candidate.exists():
            candidate = (self.layout.debates_dir / given).resolve()

        allowed = False
        if candidate.suffix.lower() == ".json":
            if candidate.parent == self.layout.debates_dir.resolve():
                allowed = True
            else:
                try:
                    relative = candidate.relative_to(self.layout.situations_dir.resolve())
                except ValueError:
                    relative = None
                allowed = (
                    relative is not None and len(relative.parts) == 3 and relative.parts[1] == "debates"
                )
        if not allowed:
            raise InvalidInput(
                "Solo se pueden reproducir transcripciones guardadas dentro de la carpeta "
                "'debates/' (o 'situations/<situación>/debates/')."
            )
        if not candidate.is_file():
            raise NotFound(f"No se encontró el archivo de replay: {raw}")
        return candidate

    def _legacy_loadable(self, path: Path) -> bool:
        try:
            self.load_legacy(path)
        except (OSError, ValueError, ValidationError) as exc:
            logger.warning("skipping unreadable debate record %s: %s", path.name, exc)
            return False
        return True
