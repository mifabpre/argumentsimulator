"""Application error types.

Every error carries a Spanish message that is safe to show to the user.
"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Base class for errors whose message is meant for the user (Spanish)."""

    def __init__(
        self,
        message_es: str,
        *,
        code: str = "",
        details: str = "",
        params: dict[str, Any] | None = None,
    ):
        super().__init__(message_es)
        self.message_es = message_es
        self.code = code  # a stable key (for example ``llm_call_failed``) the screens translate
        self.details = details  # the raw technical text, shown only behind "Detalles técnicos"
        self.params = dict(params or {})  # what the plain text needs (a slug, the agents), never shown as is

    def __str__(self) -> str:
        return self.message_es


class NotFound(AppError):
    """A requested file, situation or persona does not exist."""


class InvalidInput(AppError):
    """User-provided input (a slug, a path, a number) is not acceptable."""


class Conflict(AppError):
    """The operation would overwrite or clash with existing data."""


class LLMError(AppError):
    """A model call failed or returned unusable output."""
