"""Briefing models: one per agent, grouped per run."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class FieldSource(StrEnum):
    OVERRIDE = "override"
    LLM = "llm"
    EDITED = "edited"
    DEFAULT = "default"


BRIEFING_FIELDS: tuple[str, ...] = ("opinion", "stance", "confidence")


class Briefing(BaseModel):
    """An agent's private preparation. A failed briefing never carries an invented stance."""

    model_config = ConfigDict(extra="allow")

    agent: str
    opinion: str = ""
    initial_stance: str | None = None
    initial_confidence: int | None = Field(default=None, ge=0, le=100)
    sources: dict[str, FieldSource] = Field(default_factory=dict)
    status: Literal["ok", "failed"] = "ok"
    error: str = ""
    reviewed: bool = False
    generated_at: str = ""
    edited_at: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


class BriefingSet(BaseModel):
    model_config = ConfigDict(extra="allow")

    schema_version: int = 2
    run_id: str
    briefings: dict[str, Briefing] = Field(default_factory=dict)


class Run(BaseModel):
    """Metadata of one run (a persona snapshot plus its briefings)."""

    model_config = ConfigDict(extra="allow")

    run_id: str
    created_at: str = ""
    reason: Literal["initial", "rerun", "legacy"] = "initial"
    persona_hashes: dict[str, str] = Field(default_factory=dict)
    # Hash of the active relations at snapshot time ("" = none). Overrides are NOT part of a run.
    relations_hash: str = ""
