"""Parsing of the JSON the agents must return (turn, answer, vote).

Parsing is strict about structure and never infers meaning from free text: an unknown
stance is a protocol warning (the turn keeps the previous stance), ``wants_to_end`` must
be a JSON boolean, and a missing argument makes the whole payload invalid.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..domain.debate import RedLineFlag
from ..domain.persona import Persona
from ..domain.stance import parse_confidence, try_normalize_stance
from ..llm.parsing import extract_json_object


@dataclass
class RedLineClaim:
    index: int  # 1-based; 0 when the agent gave an invalid number
    explanation: str = ""


@dataclass
class TurnPayload:
    argument: str
    reaction: str = ""
    stance: str | None = None  # None -> not recognizable, keep the previous one
    confidence: int | None = None  # None -> missing, keep the previous one
    wants_to_end: bool = False
    red_line: RedLineClaim | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class VotePayload:
    choice: str
    confidence: int | None = None
    note: str = ""


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def parse_red_line_claim(raw_line: Any) -> RedLineClaim | None:
    """The self-reported ``red_line`` field of a reply (``None`` when the agent reported nothing)."""
    if raw_line is None or raw_line is False:
        return None
    if isinstance(raw_line, dict):
        index = raw_line.get("index")
        valid = isinstance(index, int) and not isinstance(index, bool) and index >= 1
        return RedLineClaim(int(index) if valid else 0, _text(raw_line.get("explanation")))
    return RedLineClaim(0, _text(raw_line) if isinstance(raw_line, str) else "")


def red_line_flag(persona: Persona, raw: RedLineClaim | None) -> tuple[RedLineFlag | None, str | None]:
    """Turn a self-reported claim into a flag. Returns ``(flag, warning)``.

    No claim gives ``(None, None)``. A valid 1-based index gives the persona's red-line text.
    An invalid index gives a flag with index 0 and a warning message.
    """
    if raw is None:
        return None, None
    lines = persona.red_lines
    if 1 <= raw.index <= len(lines):
        return RedLineFlag(index=raw.index, text=lines[raw.index - 1], explanation=raw.explanation), None
    return (
        RedLineFlag(index=0, text="", explanation=raw.explanation),
        f"línea roja con número no válido: {raw.index}",
    )


def parse_turn(text: str) -> TurnPayload | None:
    """A valid turn payload, or ``None`` (no JSON object, or no argument)."""
    payload = extract_json_object(text)
    if payload is None:
        return None
    argument = _text(payload.get("argument"))
    if not argument:
        return None
    warnings: list[str] = []

    stance = try_normalize_stance(payload.get("stance"))
    if stance is None:
        warnings.append(f"postura no reconocible: {payload.get('stance')!r}")
    confidence = parse_confidence(payload.get("confidence"))
    if confidence is None:
        warnings.append(f"confianza no válida: {payload.get('confidence')!r}")

    wants = payload.get("wants_to_end", False)
    if isinstance(wants, bool):
        wants_to_end = wants
    else:
        wants_to_end = False
        warnings.append(f"wants_to_end debe ser true o false (recibido: {wants!r}); se trata como false")

    claim = parse_red_line_claim(payload.get("red_line"))

    return TurnPayload(
        argument=argument,
        reaction=_text(payload.get("reaction")),
        stance=stance,
        confidence=confidence,
        wants_to_end=wants_to_end,
        red_line=claim,
        warnings=warnings,
    )


def parse_answer(text: str) -> str | None:
    payload = extract_json_object(text)
    if payload is None:
        return None
    answer = _text(payload.get("answer"))
    return answer or None


@dataclass
class InterviewPayload:
    answer: str
    red_line: RedLineClaim | None = None


def parse_interview_answer(text: str) -> InterviewPayload | None:
    """A valid interview reply needs a non-empty ``answer``; ``red_line`` is optional."""
    payload = extract_json_object(text)
    if payload is None:
        return None
    answer = _text(payload.get("answer"))
    if not answer:
        return None
    return InterviewPayload(answer=answer, red_line=parse_red_line_claim(payload.get("red_line")))


def parse_vote(text: str) -> VotePayload | None:
    """A valid vote needs a recognizable choice; the confidence may be missing."""
    payload = extract_json_object(text)
    if payload is None:
        return None
    choice = try_normalize_stance(payload.get("choice"))
    if choice is None:
        return None
    return VotePayload(
        choice=choice,
        confidence=parse_confidence(payload.get("confidence")),
        note=_text(payload.get("note")),
    )
