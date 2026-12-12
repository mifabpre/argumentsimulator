"""Persona test interview models.

An interview is a throwaway chat with one persona draft. It is not a debate: it has no
run, no briefing and no events. Only ``InterviewLog`` is ever persisted, and only when
the user asks for it.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .debate import RedLineFlag


class InterviewContext(BaseModel):
    """The optional situation context given to the persona (its own data only)."""

    model_config = ConfigDict(extra="allow")

    situation_slug: str | None = None
    brief: str = ""
    private: str = ""
    briefing_opinion: str | None = None
    briefing_stance: str | None = None
    briefing_confidence: int | None = None
    # The relations this agent HOLDS (dicts: partner, partner_slug, kind, kind_es, note).
    relations: list[Any] = Field(default_factory=list)


class InterviewAnswer(BaseModel):
    model_config = ConfigDict(extra="allow")

    question: str
    answer: str = ""
    length: int = 0
    max_chars: int = 0
    red_line: RedLineFlag | None = None
    status: Literal["ok", "failed"] = "ok"
    error: str = ""
    warnings: list[str] = Field(default_factory=list)


class InterviewLog(BaseModel):
    """The short log the user may save (``interviews/<persona>/<interview-id>.json``)."""

    model_config = ConfigDict(extra="allow")

    schema_version: int = 1
    interview_id: str
    persona_slug: str
    created_at: str = ""
    model: str = ""
    demo: bool = False
    persona: dict[str, Any]  # the draft exactly as the user had it (raw values)
    persona_issues: list[str] = Field(default_factory=list)
    context_used: bool = False
    situation_slug: str | None = None
    answers: list[InterviewAnswer] = Field(default_factory=list)


__all__ = ["InterviewAnswer", "InterviewContext", "InterviewLog"]
