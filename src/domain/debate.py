"""Debate v2 models: configuration, turns, discussions, votes and the persisted record.

Phase 2 only persists/reads these; the engine that fills them arrives in Phase 3.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .briefing import Briefing
from .overrides import OverrideSet
from .persona import Persona
from .relations import RelationSet

DebateStatus = Literal[
    "running", "paused", "voting", "completed", "closed", "interrupted", "failed"
]
OutcomeLabel = Literal["a favor", "en contra", "empate", "sin quorum", "cerrado"]
VoteChoice = Literal["a favor", "en contra", "abstencion"]


class DebateConfig(BaseModel):
    """Per-debate settings (defaults live on the situation)."""

    model_config = ConfigDict(extra="allow")

    min_turns_per_agent: int = Field(default=5, ge=1, le=20)
    # Early end through ``wants_to_end`` only counts once every agent has had this many turns.
    min_turns_before_early_end: int = Field(default=2, ge=1, le=20)
    max_rounds: int = Field(default=3, ge=1, le=10)
    plenary: bool = False
    plenary_turns_per_agent: int = Field(default=1, ge=1, le=5)
    max_parallel_pairs: int = Field(default=1, ge=1, le=6)
    persuasibility_base: int = 4
    persuasibility_step: int = 4
    verbosity_base_chars: int = 300
    verbosity_step_chars: int = 120
    max_consecutive_failures: int = 2
    seed: int = 0


class RedLineFlag(BaseModel):
    index: int
    text: str = ""
    explanation: str = ""


class Turn(BaseModel):
    model_config = ConfigDict(extra="allow")

    turn_id: str
    discussion_id: str
    round: int
    agent: str
    index_in_discussion: int = 0
    kind: Literal["discussion", "plenary"] = "discussion"
    argument: str = ""
    reaction: str = ""
    wants_to_end: bool = False
    red_line_flags: list[RedLineFlag] = Field(default_factory=list)
    raw_stance: str | None = None
    raw_confidence: int | None = None
    stance: str | None = None
    confidence: int | None = None
    capped: bool = False
    truncated: bool = False
    retry_used: bool = False
    started_at: str = ""
    finished_at: str = ""


class Discussion(BaseModel):
    model_config = ConfigDict(extra="allow")

    discussion_id: str
    round: int
    agents: tuple[str, str]
    opener: str
    turn_budget: dict[str, int] = Field(default_factory=dict)
    turns_done: dict[str, int] = Field(default_factory=dict)
    status: Literal["pending", "running", "ended"] = "pending"
    end_reason: Literal["min_turns", "agreement", "moderator", "error", "vote", "close", "interrupted"] | None = None


class Fact(BaseModel):
    fact_id: str
    text: str
    injected_at: str = ""
    delivered_to: list[str] = Field(default_factory=list)


class Question(BaseModel):
    question_id: str
    agent: str
    text: str
    answer: str = ""
    asked_at: str = ""
    answered_at: str = ""
    status: Literal["ok", "failed"] = "ok"


class Vote(BaseModel):
    agent: str
    status: Literal["ok", "failed"] = "ok"
    choice: VoteChoice | None = None
    confidence: int | None = None
    note: str = ""


class Outcome(BaseModel):
    label: OutcomeLabel | None = None
    counts: dict[str, int] = Field(default_factory=dict)
    weighted: dict[str, int] = Field(default_factory=dict)
    quorum_needed: int = 0
    decisive_votes: int = 0


class RoundInfo(BaseModel):
    round: int
    pairs: list[tuple[str, str]] = Field(default_factory=list)
    waiting: str | None = None


class DebateRecord(BaseModel):
    """Self-contained, replayable record of one debate (schema v2)."""

    model_config = ConfigDict(extra="allow")

    schema_version: int = 2
    debate_id: str
    situation_slug: str
    run_id: str
    status: DebateStatus = "running"
    created_at: str = ""
    updated_at: str = ""
    finished_at: str = ""
    model: str = ""
    demo: bool = False  # produced with --fake: simulated replies, never a real model
    config: DebateConfig = Field(default_factory=DebateConfig)
    brief: str = ""
    private: dict[str, str] = Field(default_factory=dict)
    personas: dict[str, Persona] = Field(default_factory=dict)
    briefings: dict[str, Briefing] = Field(default_factory=dict)
    overrides: OverrideSet = Field(default_factory=OverrideSet)
    # Snapshot of the run's active relations; each one goes only to its holder.
    relations: RelationSet = Field(default_factory=RelationSet)
    rounds: list[RoundInfo] = Field(default_factory=list)
    discussions: list[Discussion] = Field(default_factory=list)
    turns: list[Turn] = Field(default_factory=list)
    facts: list[Fact] = Field(default_factory=list)
    questions: list[Question] = Field(default_factory=list)
    votes: list[Vote] = Field(default_factory=list)
    outcome: Outcome | None = None
    event_count: int = 0


__all__ = [
    "DebateConfig",
    "DebateRecord",
    "DebateStatus",
    "Discussion",
    "Fact",
    "Outcome",
    "OutcomeLabel",
    "Question",
    "RedLineFlag",
    "RoundInfo",
    "Turn",
    "Vote",
    "VoteChoice",
]
