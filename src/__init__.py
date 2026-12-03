"""Debate simulator package.

Holds the shared storage layout so every module resolves paths the same way.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CAST_DIR = ROOT / "cast"
SITUATIONS_DIR = ROOT / "situations"
DEBATES_DIR = ROOT / "debates"


def ensure_dirs() -> None:
    """Create the runtime storage directories if they do not exist yet."""
    for directory in (CAST_DIR, SITUATIONS_DIR, DEBATES_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def situation_dir(name: str) -> Path:
    return SITUATIONS_DIR / name


def private_dir(name: str) -> Path:
    return situation_dir(name) / "private"


def brief_path(name: str) -> Path:
    return situation_dir(name) / "brief.md"


def opinions_path(name: str) -> Path:
    return situation_dir(name) / "opinions.json"


__all__ = [
    "ROOT",
    "CAST_DIR",
    "SITUATIONS_DIR",
    "DEBATES_DIR",
    "ensure_dirs",
    "situation_dir",
    "private_dir",
    "brief_path",
    "opinions_path",
]
