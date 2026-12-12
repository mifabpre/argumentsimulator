"""Personality enforcement done in code, never trusted to the model."""

from __future__ import annotations

import re

from ..domain.debate import DebateConfig
from ..domain.stance import from_signed_score, signed_score

TRUNCATION_MARK = " […]"
_SENTENCE_END = re.compile(r"[.!?…](?=\s|$)")


def max_confidence_delta(persuasibility: int, config: DebateConfig | None = None) -> int:
    """Largest allowed change of the signed score per turn: base + step * persuasibility."""
    cfg = config or DebateConfig()
    return cfg.persuasibility_base + cfg.persuasibility_step * persuasibility


def apply_persuasibility(
    prev_stance: str,
    prev_confidence: int,
    raw_stance: str,
    raw_confidence: int,
    persuasibility: int,
    config: DebateConfig | None = None,
) -> tuple[str, int, bool]:
    """Cap the move from the previous position to the raw one. Returns ``(stance, confidence, capped)``.

    Positions live on a signed axis (+confidence for 'a favor', -confidence for 'en contra',
    0 for the abstention), so a flip must cross zero and a stubborn agent cannot flip at once.
    """
    delta = max_confidence_delta(persuasibility, config)
    previous = signed_score(prev_stance, prev_confidence)
    wanted = signed_score(raw_stance, raw_confidence)
    new = max(previous - delta, min(previous + delta, wanted))
    capped = new != wanted
    if new == 0 and not capped and raw_stance == "abstencion":
        return "abstencion", raw_confidence, False
    stance, confidence = from_signed_score(new)
    return stance, confidence, capped


def max_argument_chars(verbosity: int, config: DebateConfig | None = None) -> int:
    cfg = config or DebateConfig()
    return cfg.verbosity_base_chars + cfg.verbosity_step_chars * verbosity


def enforce_verbosity(text: str, limit: int) -> tuple[str, bool]:
    """Cut ``text`` to ``limit`` characters at a sentence end (else a space). Returns ``(text, truncated)``."""
    if len(text) <= limit:
        return text, False
    room = max(limit - len(TRUNCATION_MARK), 1)
    window = text[:room]
    ends = [m.end() for m in _SENTENCE_END.finditer(window)]
    if ends:
        cut = window[: ends[-1]].rstrip()
    else:
        space = window.rfind(" ")
        cut = window[:space].rstrip() if space > 0 else window.rstrip()
    return cut + TRUNCATION_MARK, True
