"""Shared helpers for the services."""

from __future__ import annotations

from collections.abc import Callable

from ..config import load_config
from ..storage.paths import DataLayout

# progress(index, total, label, phase) with phase in {"start", "ok", "failed", "override"}.
ProgressCallback = Callable[[int, int, str, str], None]

MAX_AGENTS = 12


def resolve_layout(layout: DataLayout | None = None) -> DataLayout:
    """The given layout, or the one for the currently configured data root."""
    return layout if layout is not None else DataLayout(load_config().data_root)


def notify(progress: ProgressCallback | None, index: int, total: int, label: str, phase: str) -> None:
    if progress is not None:
        progress(index, total, label, phase)
