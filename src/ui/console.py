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
        "next": "bold magenta",
        "title": "bold",
        "emphasis": "bold",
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


_KEY_ITEM = re.compile(r"^(Enter|\S) (\S.*)$")


def keys_text(line: str, indent: str = "", dim_labels: bool = False, emphasize: str = "") -> Text:
    """A bar ``"M Más opciones · ? Ayuda"``: each leading key in ``key`` style, labels normal (or ``hint``).

    ``emphasize`` is a key (``"P"``) whose whole item gets the ``next`` style, to show the state to act on.
    """
    text = Text(indent)
    for position, item in enumerate(line.split(" · ")):
        if position:
            text.append(" · ", style="hint")
        match = _KEY_ITEM.match(item)
        if match is None:
            text.append(item, style="hint" if dim_labels else "")
        elif emphasize and match.group(1) == emphasize:
            text.append(item, style="next")
        else:
            text.append(match.group(1), style="key")
            text.append(" " + match.group(2), style="hint" if dim_labels else "")
    return text


def prompt_text(question: str, hint: str = "") -> Text:
    """A prompt: the question in bold and its hint (a default, a range) in ``hint``. ``plain`` stays the input prompt."""
    text = Text()
    text.append(question, style="bold")
    if hint:
        text.append(hint, style="hint")
    return text


def scale_text(word: str, number: int | None = None) -> Text:
    """A scale value: the word emphasised and its number dimmed (``poco (3)``)."""
    text = Text()
    text.append(word, style="emphasis")
    if number is not None:
        text.append(f" ({number})", style="hint")
    return text


_OK_LINE = re.compile(
    r"^\s*(Guardad[oa]|Guardé|Añadid[oa]s?|Listo|Quitad[oa]|Descripción guardada|Aceptada|Arreglé|Cambié el dato|"
    r"La conexión funciona|Ideas aceptadas|Ya lo miraste|Debate guardado|Tema '.*' (guardado|listo))"
)
_PENDING_LINE = re.compile(r"^\s*(Todavía no lo miraste|Falta crear)")
_WARN_LINE = re.compile(r"^\s*(! |Aviso:)")
_HINT_LINE = re.compile(
    r"^\s*(Cancelado|Saliste|Interrumpido|Volviste atrás|No se (creó|cambió|empezó|envió|guardó)|No escribiste|No hay |"
    r"Todavía no (tienes|hay)|Este tema todavía no|Sin preguntas|Está bien|Puedes intentarlo|Cuando quieras|"
    r"Registro:|Pausa pedida|Esperando a que|Texto vacío)"
)
_MAX_STYLED_LINE = 200


def line_style(text: str) -> str:
    """The theme style a one-line message gets from its first words (``""`` for plain text).

    Status messages start with a fixed word ("Guardado", "Añadido", "Listo"...), so the same words
    always read the same colour on every screen. Long or multi-line text (a brief, a help block) is never coloured.
    """
    if "\n" in text or len(text) > _MAX_STYLED_LINE:
        return ""
    if _OK_LINE.match(text):
        return "ok"
    if _PENDING_LINE.match(text):
        return "pending"
    if _WARN_LINE.match(text):
        return "warn"
    if _HINT_LINE.match(text):
        return "hint"
    return ""


def say_text(text: str) -> Text:
    """``text`` as a ``Text`` (user text is never read as markup) with the style of its first words."""
    return Text(text, style=line_style(text))


_CONTROL = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")


def clean_text(text: Text) -> Text:
    """``text`` without ESC and the other C0 control characters (tab stays), spans kept in place."""
    plain = text.plain
    kept = [i for i, ch in enumerate(plain) if not _CONTROL.match(ch)]
    if len(kept) == len(plain):
        return text
    new_index = {old: new for new, old in enumerate(kept)}
    cleaned = Text("".join(plain[i] for i in kept), style=text.style)
    for span in text.spans:
        start = next((new_index[i] for i in range(span.start, span.end) if i in new_index), None)
        if start is None:
            continue
        end = max(new_index[i] for i in range(span.start, span.end) if i in new_index) + 1
        cleaned.stylize(span.style, start, end)
    return cleaned


def ansi_prompt(text: Text) -> str:
    """``text`` as an ANSI string for prompt_toolkit (it keeps the theme styles; text cannot inject escapes)."""
    import io

    text = clean_text(text)
    buffer = io.StringIO()
    Console(
        file=buffer, force_terminal=True, color_system="standard", width=10_000, highlight=False, theme=THEME,
        soft_wrap=True,
    ).print(text, end="")
    return buffer.getvalue()


def help_text(block: str) -> Text:
    """A help block whose indented lines start with a command: the command gets the ``key`` style."""
    text = Text()
    pattern = re.compile(r"^(\s+)(\d+\. \S+|\S+(?: <\S+>| \[\S+\])*)(\s{2,}.*)$")
    structured = any(pattern.match(line) for line in block.split("\n"))
    for number, line in enumerate(block.split("\n")):
        if number:
            text.append("\n")
        match = pattern.match(line)
        if match:
            text.append(match.group(1))
            text.append(match.group(2), style="key")
            text.append(match.group(3))
        else:  # a heading (first line, or one ending in ":") of a structured block is a title; prose stays normal
            heading = structured and line and not line[0].isspace() and (number == 0 or line.endswith(":"))
            text.append(line, style="title" if heading else "")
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
