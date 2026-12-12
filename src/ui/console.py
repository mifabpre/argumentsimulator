"""The rich console used by every screen, plus Spanish warn/error/success helpers."""

from __future__ import annotations

import re
import sys
import zlib
from collections.abc import Iterable
from typing import TextIO

from rich.console import Console
from rich.text import Text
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
        "key": "bold cyan",
        "crumb.current": "bold cyan",
        "crumb.dim": "dim",
        # Agents get one of these by position in the cast; red is reserved for errors.
        "agent.0": "cyan",
        "agent.1": "green",
        "agent.2": "yellow",
        "agent.3": "bright_blue",
        "agent.4": "bright_magenta",
        "agent.5": "bright_cyan",
        "moderator": "bold white on magenta",
    }
)

AGENT_PALETTE_SIZE = 6
MODERATOR_STYLE = "moderator"


def agent_style(index_or_name: int | str) -> str:
    """Theme style of an agent: by position in the cast (stable) or, for a bare name, by a stable hash."""
    if isinstance(index_or_name, int):
        index = index_or_name
    else:
        index = zlib.crc32(index_or_name.encode("utf-8"))
    return f"agent.{index % AGENT_PALETTE_SIZE}"


def agent_styles(slugs: Iterable[str]) -> dict[str, str]:
    """Slug -> style, by position in ``slugs`` (the cast order), so every screen agrees."""
    return {slug: agent_style(index) for index, slug in enumerate(slugs)}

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


_MENU_ITEM = re.compile(r"^(\S+?\))(\s.*)$")


def menu_text(line: str, indent: str = "") -> Text:
    """A menu line (``"1) abrir · n) nueva"``) as Text with each ``key)`` in the ``key`` style."""
    text = Text(indent)
    for position, item in enumerate(line.split(" · ")):
        if position:
            text.append(" · ", style="hint")
        match = _MENU_ITEM.match(item)
        if match:
            text.append(match.group(1), style="key")
            text.append(match.group(2))
        else:
            text.append(item)
    return text


def help_text(block: str) -> Text:
    """A help block whose indented lines start with a command: the command gets the ``key`` style."""
    text = Text()
    for number, line in enumerate(block.split("\n")):
        if number:
            text.append("\n")
        match = re.match(r"^(\s+)(\S+(?: <\S+>| \[\S+\])*)(\s{2,}.*)$", line)
        if match:
            text.append(match.group(1))
            text.append(match.group(2), style="key")
            text.append(match.group(3))
        else:
            text.append(line)
    return text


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
