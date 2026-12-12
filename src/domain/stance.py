"""Stance vocabulary and confidence helpers.

The on-disk token for the abstention is ``abstencion`` (no accent); use
``display_stance`` only for user-facing text.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

STANCES: tuple[str, ...] = ("a favor", "en contra", "abstencion")
STANCE_VALUES = STANCES  # legacy name kept for the old modules

# Exact matches after accent folding and whitespace collapsing.
_STANCE_EXACT: dict[str, str] = {
    "a favor": "a favor",
    "favor": "a favor",
    "in favor": "a favor",
    "en contra": "en contra",
    "contra": "en contra",
    "against": "en contra",
    "abstencion": "abstencion",
    "abstention": "abstencion",
    "abstain": "abstencion",
}

# Substring matches. Only phrases that cannot appear as an accidental fragment.
_STANCE_SUBSTRING: tuple[tuple[str, str], ...] = (
    ("a favor", "a favor"),
    ("in favor", "a favor"),
    ("en contra", "en contra"),
    ("abstencion", "abstencion"),
    ("abstention", "abstencion"),
    ("abstain", "abstencion"),
)


def fold(text: Any) -> str:
    """Lowercase, strip accents, and collapse whitespace."""
    if text is None:
        return ""
    decomposed = unicodedata.normalize("NFKD", str(text))
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(ascii_only.lower().split())


def try_normalize_stance(value: Any) -> str | None:
    """Map free-form output onto the vocabulary, or ``None`` when it is not recognizable."""
    folded = fold(value)
    if folded in _STANCE_EXACT:
        return _STANCE_EXACT[folded]
    for needle, canonical in _STANCE_SUBSTRING:
        if needle in folded:
            return canonical
    return None


def normalize_stance(value: Any) -> str:
    """Lenient mapping used by the legacy models: anything unknown becomes an abstention."""
    return try_normalize_stance(value) or "abstencion"


def display_stance(value: Any) -> str:
    """Return the stance token for display, fixing 'abstencion' -> 'abstención'.

    Only for user-facing prints. Never use it for stored data, prompts, or JSON.
    """
    normalized = normalize_stance(value)
    if normalized == "abstencion":
        return "abstención"
    return normalized


def parse_confidence(value: Any) -> int | None:
    """Read a 0-100 confidence; ``None`` when the value holds no number at all.

    A numeric value outside the range is clamped (model noise, not a user parameter).
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return max(0, min(100, int(round(value))))
    if isinstance(value, str):
        match = re.search(r"-?\d+", value)
        if match:
            return max(0, min(100, int(match.group(0))))
    return None


def coerce_confidence(value: Any, default: int = 50) -> int:
    """Clamp any model-provided confidence into the 0-100 integer range."""
    parsed = parse_confidence(value)
    return default if parsed is None else parsed


def signed_score(stance: str, confidence: int) -> int:
    """+confidence for 'a favor', -confidence for 'en contra', 0 for the abstention."""
    token = normalize_stance(stance)
    if token == "a favor":
        return confidence
    if token == "en contra":
        return -confidence
    return 0


def from_signed_score(score: int) -> tuple[str, int]:
    """Inverse of ``signed_score``; a zero score is an abstention with confidence 0."""
    if score > 0:
        return "a favor", score
    if score < 0:
        return "en contra", -score
    return "abstencion", 0
