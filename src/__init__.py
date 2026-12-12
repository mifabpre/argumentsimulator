"""Debate simulator package.

Holds the storage layout helpers so every module resolves paths the same way.
Every helper reads the configuration at call time, so a test (or ``--data-root``)
can point the whole application at another data root.
"""

from __future__ import annotations

from pathlib import Path

from .config import load_config
from .storage.paths import DataLayout

__version__ = "0.1.0"

ROOT = Path(__file__).resolve().parent.parent


def data_layout() -> DataLayout:
    """The data layout for the currently configured data root."""
    return DataLayout(load_config().data_root)


def cast_dir() -> Path:
    return data_layout().cast_dir


def situations_dir() -> Path:
    return data_layout().situations_dir


def debates_dir() -> Path:
    return data_layout().debates_dir


def ensure_dirs() -> None:
    """Create the runtime storage directories if they do not exist yet."""
    layout = data_layout()
    for directory in (layout.cast_dir, layout.situations_dir, layout.debates_dir):
        directory.mkdir(parents=True, exist_ok=True)


def situation_dir(name: str) -> Path:
    return data_layout().situation_dir(name)


def private_dir(name: str) -> Path:
    return data_layout().private_dir(name)


def private_file(situation: str, agent: str) -> Path:
    return data_layout().private_file(situation, agent)


def brief_path(name: str) -> Path:
    return data_layout().brief_path(name)


def opinions_path(name: str) -> Path:
    return data_layout().opinions_path(name)


def cast_file(slug: str) -> Path:
    return data_layout().cast_file(slug)


__all__ = [
    "ROOT",
    "__version__",
    "data_layout",
    "cast_dir",
    "situations_dir",
    "debates_dir",
    "ensure_dirs",
    "situation_dir",
    "private_dir",
    "private_file",
    "brief_path",
    "opinions_path",
    "cast_file",
]
