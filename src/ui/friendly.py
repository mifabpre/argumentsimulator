"""Plain-language error text for the screens.

The CLI and ``--plain`` keep the exact ``message_es``. The screens call ``friendly`` and show
the short text and the next step. The technical text stays behind "Detalles técnicos".
"""

from __future__ import annotations

from dataclasses import dataclass

from ..errors import AppError

ASK_THE_INSTALLER = "Pide ayuda a quien te lo instaló."

_NOT_RESPONDING = "La inteligencia artificial no respondió. Lo que ya estaba hecho está guardado."

_BY_CODE: dict[str, tuple[str, str]] = {
    "llm_sdk_missing": ("Falta un componente del programa.", ASK_THE_INSTALLER),
    "llm_start_failed": (_NOT_RESPONDING, ASK_THE_INSTALLER),
    "llm_call_failed": (_NOT_RESPONDING, ASK_THE_INSTALLER),
    "llm_empty_reply": (_NOT_RESPONDING, ASK_THE_INSTALLER),
}


@dataclass(frozen=True)
class FriendlyMessage:
    """What a screen shows for an error: a plain text, one next step, and the technical text."""

    text: str
    next_step: str
    details: str


def friendly(exc: BaseException, names: dict[str, str] | None = None) -> FriendlyMessage:
    """The plain message of an error.

    An error with a known ``code`` gets the plain text and the next step. Any other error
    keeps its own text (``message_es``) with no next step. ``names`` (slug to display name)
    is reserved for the texts of later phases.
    """
    if not isinstance(exc, AppError):
        return FriendlyMessage(text=str(exc), next_step="", details="")
    known = _BY_CODE.get(exc.code)
    if known is None:
        return FriendlyMessage(text=exc.message_es, next_step="", details=exc.details)
    return FriendlyMessage(text=known[0], next_step=known[1], details=exc.details or exc.message_es)
