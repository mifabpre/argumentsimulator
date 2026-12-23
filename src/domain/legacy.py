"""Legacy (v1) models. Read-only: they describe files written before the redesign."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from ._util import coerce_text
from .persona import Persona
from .stance import coerce_confidence, normalize_stance


class LegacyAgentBriefing(BaseModel):
    """One entry of a v1 ``opinions.json``."""

    persona: Persona
    opinion: str = ""
    private_knowledge: str = ""
    initial_stance: str = "abstencion"
    initial_confidence: int = Field(default=50, ge=0, le=100)

    @field_validator("opinion", "private_knowledge", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> Any:
        return coerce_text(value)

    @field_validator("initial_stance", mode="before")
    @classmethod
    def _clean_stance(cls, value: Any) -> Any:
        return normalize_stance(value)

    @field_validator("initial_confidence", mode="before")
    @classmethod
    def _clean_confidence(cls, value: Any) -> Any:
        return coerce_confidence(value)


class LegacyStance(BaseModel):
    """One v1 turn payload."""

    stance: str = "abstencion"
    confidence: int = Field(default=50, ge=0, le=100)
    argument: str = ""
    reaction: str = ""

    @field_validator("stance", mode="before")
    @classmethod
    def _clean_stance(cls, value: Any) -> Any:
        return normalize_stance(value)

    @field_validator("confidence", mode="before")
    @classmethod
    def _clean_confidence(cls, value: Any) -> Any:
        return coerce_confidence(value)

    @field_validator("argument", "reaction", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> Any:
        return coerce_text(value)


class LegacyTurn(BaseModel):
    round: int = 1
    speaker: str
    stance: LegacyStance


class LegacyVote(BaseModel):
    agent: str
    choice: str = "abstencion"
    note: str = ""

    @field_validator("choice", mode="before")
    @classmethod
    def _clean_choice(cls, value: Any) -> Any:
        return normalize_stance(value)

    @field_validator("note", mode="before")
    @classmethod
    def _clean_note(cls, value: Any) -> Any:
        return coerce_text(value)


class LegacyDebateRecord(BaseModel):
    """A v1 debate transcript (``debates/<situation>_<stamp>.json``)."""

    situation_name: str
    cast_slugs: list[str] = Field(default_factory=list)
    brief: str = ""
    turns: list[LegacyTurn] = Field(default_factory=list)
    votes: list[LegacyVote] = Field(default_factory=list)
    outcome: str = "sin consenso"
    saved_at: str = ""
    transcript_md: str = ""
