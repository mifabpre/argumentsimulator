"""One guided menu pattern for every screen: the next step large, a short list, "Más opciones" last."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from rich import box
from rich.console import Group
from rich.markup import escape
from rich.panel import Panel
from rich.text import Text

from .. import console as ui_console
from .. import texts
from ..input import HELP_WORDS, PROMPT_ARROW, Back
from .context import Context

_OWN_KEY = re.compile(r"^(\S{1,5})\) (.*)$")


@dataclass(frozen=True)
class GuidedOption:
    """One entry of a guided menu. ``label_es`` may start with its own key (``"R) Empezar de nuevo"``)."""

    key: str
    label_es: str


def _split_key(label: str) -> tuple[str, str]:
    """``("R", "Empezar")`` for ``"R) Empezar"``; ``("", label)`` when the label has no own key."""
    match = _OWN_KEY.match(label)
    return (match.group(1), match.group(2)) if match else ("", label)


def _show_next_panel(ctx: Context, next_label: str, hint: str) -> None:
    lines: list[Text] = [Text(next_label, style="next")]
    if hint:
        lines.append(Text(hint, style="hint"))
    ctx.console.print(
        Panel(
            Group(*lines), title=Text(texts.NEXT_PANEL_TITLE, style="next"), title_align="left", box=box.ROUNDED,
            border_style="next", padding=(1, 2),
        )
    )


def _footer(has_more: bool, back: bool, enter: str = "") -> str:
    parts = ([enter] if enter else []) + ([texts.GUIDED_FOOTER_MORE] if has_more else []) + [texts.GUIDED_FOOTER_HELP]
    if back:
        parts.append(texts.GUIDED_FOOTER_BACK)
    return " · ".join(parts)


def _print_full(ctx: Context, items: Sequence[GuidedOption], first_number: int) -> dict[str, str]:
    """Print ``items``. Returns the shortcuts (lowercase key -> option key) their own keys create."""
    shortcuts: dict[str, str] = {}
    number = first_number
    for option in items:
        own, text = _split_key(option.label_es)
        if own:
            ctx.console.print(ui_console.menu_text(f"{own}) {text}", indent="  "))
            if len(own) == 1:
                shortcuts.setdefault(own.lower(), option.key)
        else:
            ctx.console.print(ui_console.menu_text(f"{number}) {text}", indent="  "))
            number += 1
    return shortcuts


def guided_choice(
    ctx: Context,
    screen_key: str,
    main: Sequence[GuidedOption],
    more: Sequence[GuidedOption] = (),
    aliases: Mapping[str, str] | None = None,
    next_label: str | None = None,
    *,
    next_key: str = "next",
    next_hint: str | None = None,
    title: str = "",
    back: bool = True,
    footer_enter: str = "",
    help_extra: str = "",
    completions: Sequence[str] | None = None,
) -> str:
    """Show the screen's guided menu and return the key of the chosen option.

    With ``next_label`` the large panel shows it and Enter returns ``next_key``. ``main`` is shown with
    numbers, then "Más opciones" (when ``more`` is not empty); ``m`` (or its number) shows ``more``
    after ``main``. ``aliases`` map a typed word to an option key and work even when ``more`` is hidden.
    ``?`` and ``ayuda`` show ``texts.HELP_BY_SCREEN[screen_key]``; ``b`` raises ``Back`` (when ``back``).
    """
    shortcuts: dict[str, str] = {word.lower(): key for word, key in (aliases or {}).items()}
    if next_label is not None:
        _show_next_panel(ctx, next_label, texts.PRESS_ENTER if next_hint is None else next_hint)
    if title:
        ctx.console.print(f"[title]{escape(title)}[/title]")
    # Numbers of the full list: main first, then more (display-only items with their own key take none).
    numbered: list[GuidedOption] = [o for o in main if not _split_key(o.label_es)[0]]
    more_numbered = [o for o in more if not _split_key(o.label_es)[0]]
    shortcuts.update({k: v for k, v in _print_full(ctx, main, 1).items() if k not in shortcuts})
    more_has_number = bool(numbered)  # with no main list, "Más opciones" is the key M only
    if more:
        if more_has_number:
            ctx.console.print(ui_console.menu_text(f"{len(numbered) + 1}) {texts.MORE_OPTIONS}", indent="  "))
        for option in more:  # the keys of the hidden options always work
            own, _ = _split_key(option.label_es)
            if own and len(own) == 1:
                shortcuts.setdefault(own.lower(), option.key)
    ctx.console.print(ui_console.keys_text(_footer(bool(more), back, footer_enter), dim_labels=True))
    expanded = False
    all_numbered = numbered + more_numbered
    words = list(completions or [])
    while True:
        answer = ctx.prompter.read_styled(PROMPT_ARROW, words or None).strip()
        lowered = answer.lower()
        if not answer:
            if next_label is not None:
                return next_key
            continue
        if lowered in HELP_WORDS:
            ctx.say(texts.HELP_BY_SCREEN.get(screen_key, ""))
            if help_extra:
                ctx.say(help_extra)
            continue
        if back and lowered in ("b", "volver"):
            raise Back
        if more and lowered == "m" and "m" not in shortcuts:
            _expand(ctx, main, more)
            expanded = True
            continue
        if more and more_has_number and not expanded and lowered == str(len(numbered) + 1):
            _expand(ctx, main, more)
            expanded = True
            continue
        if lowered in shortcuts:
            return shortcuts[lowered]
        if answer.isdigit():
            limit = len(all_numbered) if expanded else len(numbered)
            if 1 <= int(answer) <= limit:
                return all_numbered[int(answer) - 1].key
        ctx.prompter.warn(texts.UNKNOWN_OPTION)


def _expand(ctx: Context, main: Sequence[GuidedOption], more: Sequence[GuidedOption]) -> None:
    """Print every option: ``main`` and then ``more``, numbered in one run (own-key items on one line)."""
    _print_full(ctx, main, 1)
    if all(_split_key(o.label_es)[0] for o in more):
        line = " · ".join(f"{own}) {text}" for own, text in (_split_key(o.label_es) for o in more))
        ctx.console.print(ui_console.menu_text(line, indent="  "))
    else:
        _print_full(ctx, more, sum(1 for o in main if not _split_key(o.label_es)[0]) + 1)
