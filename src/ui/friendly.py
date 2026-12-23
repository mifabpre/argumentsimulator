"""Plain-language error text for the screens.

The CLI and ``--plain`` keep the exact ``message_es``. The screens call ``friendly`` and show
one plain sentence and one next step. The technical text stays behind "Detalles técnicos".
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from ..errors import AppError, Conflict, InvalidInput
from .texts import ASK_THE_INSTALLER, display_name, is_plain

_NOT_RESPONDING = "La inteligencia artificial no respondió. Lo que ya estaba hecho está guardado."

GENERIC_TEXT = "Algo salió mal. Lo que ya estaba guardado se conserva."
GENERIC_NEXT_STEP = "Pulsa Enter para seguir. Si se repite, pide ayuda a quien te lo instaló."
PLAIN_NEXT_STEP = "Pulsa Enter para seguir."

# What the screen does when the user presses Enter after the message (``FriendlyMessage.action``).
ACTION_MIGRATE = "migrate"
ACTION_CAST = "cast"
ACTION_PREPARATION = "preparation"
ACTION_RERUN = "rerun"

_BY_CODE: dict[str, tuple[str, str, str]] = {
    "llm_sdk_missing": ("Falta un componente del programa.", ASK_THE_INSTALLER, ""),
    "llm_start_failed": (_NOT_RESPONDING, ASK_THE_INSTALLER, ""),
    "llm_call_failed": (_NOT_RESPONDING, ASK_THE_INSTALLER, ""),
    "llm_empty_reply": (_NOT_RESPONDING, ASK_THE_INSTALLER, ""),
    "llm_bad_json": (
        "La IA respondió algo que el programa no entendió.",
        "Pulsa Enter para intentarlo otra vez.",
        "",
    ),
    "situation_not_found": ("No encontré ese tema de debate.", "Pulsa Enter para volver a la lista.", ""),
    "legacy_situation": (
        "Este tema se guardó con una versión anterior del programa.",
        "Pulsa Enter para arreglarlo. No se borra nada.",
        ACTION_MIGRATE,
    ),
    "damaged_file": ("No pude leer los datos de este tema.", ASK_THE_INSTALLER, ""),
    "persona_not_found": ("No encontré ese personaje.", "Pulsa Enter para crearlo ahora.", ACTION_CAST),
    "cast_changed": (
        "Cambiaste quién participa después de la última preparación.",
        "Pulsa Enter para empezar de nuevo con los cambios.",
        ACTION_RERUN,
    ),
    "invalid_slug": ("Ese nombre no sirve.", "Escribe un nombre con al menos una letra o un número.", ""),
}


@dataclass(frozen=True)
class FriendlyMessage:
    """What a screen shows for an error: a plain text, one next step, and the technical text."""

    text: str
    next_step: str
    details: str
    action: str = ""  # what Enter does next (one of the ``ACTION_`` values), empty for "just continue"


def _names_text(agents: list[str], names: Mapping[str, str] | None) -> str:
    return ", ".join(display_name(agent, names) for agent in agents)


def friendly(exc: BaseException, names: Mapping[str, str] | None = None) -> FriendlyMessage:
    """The plain message of an error.

    A known ``code`` gives its text and next step (``names`` maps a slug to the name to show). An
    ``InvalidInput`` or a ``Conflict`` without a known code shows its own text when that text is
    plain. Everything else gets the generic sentence. ``details`` always holds the raw text.
    """
    if not isinstance(exc, AppError):
        return FriendlyMessage(GENERIC_TEXT, GENERIC_NEXT_STEP, str(exc))
    details = exc.details or exc.message_es
    code = exc.code
    if code == "briefings_not_ready":
        agents = [str(a) for a in exc.params.get("agents", [])]
        who = _names_text(agents, names)
        text = f"Todavía falta preparar a algunos personajes: {who}." if who else "Todavía falta preparar a algunos personajes."
        return FriendlyMessage(text, "Pulsa Enter para ir a la Preparación.", details, ACTION_PREPARATION)
    known = _BY_CODE.get(code)
    if known is not None:
        return FriendlyMessage(known[0], known[1], details, known[2])
    if isinstance(exc, (InvalidInput, Conflict)) and is_plain(exc.message_es):
        return FriendlyMessage(exc.message_es, PLAIN_NEXT_STEP, details)
    return FriendlyMessage(GENERIC_TEXT, GENERIC_NEXT_STEP, details)
