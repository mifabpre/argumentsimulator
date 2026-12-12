"""Persistence of saved interview logs: ``interviews/<persona-slug>/<interview-id>.json``.

Nothing here runs unless the user asks to save a log. The folder is outside ``cast/`` and
``situations/``, so personas, situations and debate lists never see it.
"""

from __future__ import annotations

import logging
import secrets
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from ..domain.interview import InterviewLog
from ..errors import InvalidInput, NotFound
from .jsonio import read_json_tolerant, write_json_atomic
from .paths import DataLayout, validate_slug

logger = logging.getLogger(__name__)


class InterviewStore:
    def __init__(self, layout: DataLayout):
        self.layout = layout

    def new_interview_id(self, persona_slug: str, demo: bool = False) -> str:
        """``<UTC %Y%m%dT%H%M%S%fZ>-<4 hex>`` (``-demo-<4 hex>`` for --fake); never an existing id."""
        while True:
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            candidate = f"{stamp}-{'demo-' if demo else ''}{secrets.token_hex(2)}"
            if not self.layout.interview_file(persona_slug, candidate).exists():
                return candidate

    def save(self, log: InterviewLog) -> Path:
        target = self.layout.interview_file(log.persona_slug, log.interview_id)
        write_json_atomic(target, log.model_dump(mode="json"))
        return target

    def load(self, persona_slug: str, interview_id: str) -> InterviewLog:
        target = self.layout.interview_file(persona_slug, interview_id)
        data, warning = read_json_tolerant(target)
        if warning is not None:
            raise NotFound(f"No se pudo leer la entrevista '{interview_id}': {warning}")
        try:
            return InterviewLog.model_validate(data)
        except ValidationError as exc:
            raise InvalidInput(f"La entrevista '{interview_id}' no tiene el formato esperado: {exc}") from exc

    def list_logs(self, persona_slug: str) -> list[InterviewLog]:
        """Every readable log of one persona, oldest first. Unreadable files are skipped."""
        directory = self.layout.interviews_dir / validate_slug(persona_slug)
        if not directory.is_dir():
            return []
        logs: list[InterviewLog] = []
        for target in sorted(directory.glob("*.json")):
            data, warning = read_json_tolerant(target)
            if warning is not None:
                logger.warning("skipping unreadable interview file %s", target.name)
                continue
            try:
                logs.append(InterviewLog.model_validate(data))
            except ValidationError as exc:
                logger.warning("skipping invalid interview log %s: %s", target.name, exc)
        logs.sort(key=lambda log: (log.created_at, log.interview_id))
        return logs
