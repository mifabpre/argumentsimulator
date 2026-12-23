"""The plain message after an unexpected crash, and the pause that keeps the window open."""

from __future__ import annotations

import sys

CRASH_MESSAGE_ES = (
    "Algo salió mal y el programa se cerró. Lo que ya estaba guardado se conserva. "
    "Pide ayuda a quien te lo instaló."
)
CLOSE_PROMPT_ES = "Pulsa Enter para cerrar esta ventana"


def has_tty() -> bool:
    """True when there is a console to read from and to write to."""
    return bool(sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty())


def show_crash() -> None:
    """Say that the program closed, in plain words. With a console, wait for Enter."""
    _say("")
    _say(CRASH_MESSAGE_ES)
    if not has_tty():
        return
    try:
        input(f"{CLOSE_PROMPT_ES}: ")
    except (EOFError, KeyboardInterrupt, UnicodeError, OSError):
        pass


def _say(text: str) -> None:
    """Print without ever raising: an unencodable character is replaced, not fatal."""
    try:
        print(text)
        return
    except UnicodeError:
        pass
    except Exception:
        return
    try:
        encoding = getattr(sys.stdout, "encoding", None) or "ascii"
        print(text.encode(encoding, errors="replace").decode(encoding, errors="replace"))
    except Exception:
        pass
