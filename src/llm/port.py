"""Protocols every LLM runtime implements (real or fake)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..errors import LLMError

__all__ = ["LLMError", "LLMRuntime", "LLMSession"]


@runtime_checkable
class LLMSession(Protocol):
    """One persistent conversation with the model."""

    def send(self, text: str) -> str:
        """Send one prompt and return the reply text. Raises ``LLMError``."""
        ...

    def abort(self) -> None:
        """Best-effort cancel of an in-flight prompt (may be called from another thread)."""
        ...


@runtime_checkable
class LLMRuntime(Protocol):
    """Owns the model backend and hands out sessions."""

    def start(self) -> None: ...

    def close(self) -> None: ...

    def open_session(self, label: str) -> LLMSession:
        """Create a persistent session. ``label`` identifies it (a persona slug)."""
        ...

    def one_shot(self, prompt: str) -> str:
        """Run one throwaway prompt in a fresh session."""
        ...

    def __enter__(self) -> LLMRuntime: ...

    def __exit__(self, *args: object) -> None: ...
