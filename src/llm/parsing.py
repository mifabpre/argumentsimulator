"""Best-effort extraction of JSON from model replies (single implementation)."""

from __future__ import annotations

import json
from typing import Any


def strip_code_fence(text: str) -> str:
    """Remove a surrounding markdown code fence, if any."""
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    lines = stripped.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip().startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _extract(text: str, opener: str, kind: type) -> Any | None:
    cleaned = strip_code_fence(text or "")
    if not cleaned:
        return None
    try:
        parsed = json.loads(cleaned)
    except (json.JSONDecodeError, ValueError):
        parsed = None
    if isinstance(parsed, kind):
        return parsed

    # Scan for the first well-formed value that starts at an opener character.
    decoder = json.JSONDecoder()
    position = cleaned.find(opener)
    while position != -1:
        try:
            candidate, _ = decoder.raw_decode(cleaned, position)
        except (json.JSONDecodeError, ValueError):
            candidate = None
        if isinstance(candidate, kind):
            return candidate
        position = cleaned.find(opener, position + 1)
    return None


def extract_json_object(text: str) -> dict[str, Any] | None:
    """Return the first JSON object found in ``text``, or None."""
    return _extract(text, "{", dict)


def extract_json_array(text: str) -> list[Any] | None:
    """Return the first JSON array found in ``text``, or None."""
    return _extract(text, "[", list)
