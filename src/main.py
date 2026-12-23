"""Compatibility shim: the CLI lives in ``src.ui.cli``."""

from __future__ import annotations

from .ui.cli import main

__all__ = ["main"]
