"""Debate events emitted by the engine (consumed by renderers and the event log)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class EventType(StrEnum):
    DEBATE_STARTED = "debate_started"
    SESSION_PRIMING_STARTED = "session_priming_started"
    SESSION_READY = "session_ready"
    SESSION_FAILED = "session_failed"
    ROUND_STARTED = "round_started"
    PAIRING_NOTE = "pairing_note"
    DISCUSSION_STARTED = "discussion_started"
    TURN_STARTED = "turn_started"
    TURN_FINISHED = "turn_finished"
    TURN_FAILED = "turn_failed"
    PROTOCOL_WARNING = "protocol_warning"
    STANCE_CHANGED = "stance_changed"
    CONFIDENCE_CAPPED = "confidence_capped"
    ARGUMENT_TRUNCATED = "argument_truncated"
    RED_LINE_FLAGGED = "red_line_flagged"
    END_REQUESTED = "end_requested"
    DISCUSSION_ENDED = "discussion_ended"
    DISCUSSION_REOPENED = "discussion_reopened"
    EXTRA_TURNS_GRANTED = "extra_turns_granted"
    ROUND_ENDED = "round_ended"
    STALEMATE_DETECTED = "stalemate_detected"
    PLENARY_STARTED = "plenary_started"
    PLENARY_ENDED = "plenary_ended"
    FACT_INJECTED = "fact_injected"
    QUESTION_ASKED = "question_asked"
    QUESTION_ANSWERED = "question_answered"
    QUESTION_FAILED = "question_failed"
    PAUSE_REQUESTED = "pause_requested"
    PAUSED = "paused"
    RESUMED = "resumed"
    STEP_DONE = "step_done"
    VOTE_STARTED = "vote_started"
    VOTE_CAST = "vote_cast"
    VOTE_FAILED = "vote_failed"
    OUTCOME_DECIDED = "outcome_decided"
    DEBATE_CLOSED = "debate_closed"
    DEBATE_INTERRUPTED = "debate_interrupted"
    DEBATE_COMPLETED = "debate_completed"
    ERROR = "error"
    SAVED = "saved"


class Event(BaseModel):
    """One event: monotonic ``seq``, UTC ``ts``, a ``type`` and a free-form ``data`` payload."""

    model_config = ConfigDict(extra="allow")

    seq: int
    ts: str
    type: EventType
    data: dict[str, Any] = Field(default_factory=dict)
