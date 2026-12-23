"""Small text helpers shared by the domain models."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def coerce_text(value: Any, default: str = "") -> str:
    """Turn any loosely typed model value into a stripped string."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        return "\n".join(coerce_text(item) for item in value if item is not None).strip()
    return str(value).strip()


def utc_now_iso() -> str:
    """Current UTC time as an ISO string with second precision."""
    return datetime.now(UTC).isoformat(timespec="seconds")
