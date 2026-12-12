"""The rich console used by every screen, plus Spanish warn/error/success helpers."""

from __future__ import annotations

import sys
from typing import TextIO

from rich.console import Console
from rich.theme import Theme

THEME = Theme(
    {
        "ok": "green",
        "pending": "yellow",
        "blocked": "red",
        "warn": "yellow",
        "err": "bold red",
        "hint": "dim",
        "next": "bold cyan",
        "title": "bold",
    }
)

_console: Console | None = None


def make_console(
    file: TextIO | None = None,
    plain: bool = False,
    record: bool = False,
    width: int | None = None,
) -> Console:
    """A console. ``plain`` disables colors and styles; ``file=None`` follows ``sys.stdout``."""
    return Console(
        file=file,
        theme=THEME,
        no_color=plain,
        highlight=False,
        emoji=False,
        record=record,
        width=width,
        force_terminal=False if plain else None,
        soft_wrap=False,
    )


def get_console() -> Console:
    """The process-wide console (created lazily so tests can replace it)."""
    global _console
    if _console is None:
        _console = make_console()
    return _console


def set_console(console: Console | None) -> None:
    global _console
    _console = console


def reconfigure_stdio() -> None:
    """Make stdin, stdout and stderr UTF-8 so accents survive on any Windows console."""
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass


def warn(console: Console, text: str) -> None:
    console.print(f"[warn]{_esc(text)}[/warn]")


def error(console: Console, text: str) -> None:
    console.print(f"[err]Error:[/err] {_esc(text)}")


def success(console: Console, text: str) -> None:
    console.print(f"[ok]{_esc(text)}[/ok]")


def hint(console: Console, text: str) -> None:
    console.print(f"[hint]{_esc(text)}[/hint]")


def _esc(text: str) -> str:
    from rich.markup import escape

    return escape(text)
