"""Shared fixtures for the test suite.

Only fixtures that more than one test module uses belong here. The fake
runtime protocol and the temp-directory fixture arrive with the engine and
persistence tests (T03); the model payload builders live here because both the
model tests and the later persona tests describe the same untrusted payloads.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """Absolute path of the repository root."""
    return REPO_ROOT


@pytest.fixture
def persona_payload() -> Callable[..., dict[str, Any]]:
    """Build a minimal persona payload exactly as the model layer receives it."""

    def build(**overrides: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "slug": "elena-marchetti",
            "name": "Elena Marchetti",
            "archetype": "pragmatic operator",
        }
        payload.update(overrides)
        return payload

    return build
