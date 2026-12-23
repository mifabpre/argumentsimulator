"""Helpers to drive the terminal screens without a terminal: scripted answers, recorded console."""

from __future__ import annotations

import io
from collections.abc import Sequence
from typing import Any

from src.ui.console import make_console
from src.ui.input import Prompter
from src.ui.tui.context import Context


class ScriptedReader:
    """A ``Reader`` that returns queued answers; exceptions in the queue are raised.

    An empty queue raises ``EOFError`` (the user closed the input).
    """

    def __init__(self, answers: Sequence[Any]):
        self.answers = list(answers)
        self.prompts: list[str] = []

    def __call__(self, prompt: str, completions: Sequence[str] | None = None) -> str:
        self.prompts.append(prompt)
        if not self.answers:
            raise EOFError
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException) or (isinstance(answer, type) and issubclass(answer, BaseException)):
            raise answer
        return answer


def make_ctx(
    answers: Sequence[Any] = (),
    runtime: Any = None,
    plain: bool = True,
    interactive: bool = False,
    **kwargs: Any,
) -> tuple[Context, ScriptedReader]:
    """A context with a recorded console (width 100) and scripted answers."""
    console = make_console(file=io.StringIO(), plain=plain, record=True, width=100)
    reader = ScriptedReader(answers)
    ctx = Context(
        console=console,
        prompter=Prompter(console, reader),
        runtime_factory=lambda: runtime,
        plain=plain,
        interactive=interactive,
        **kwargs,
    )
    return ctx, reader


def screen_text(ctx: Context) -> str:
    """Everything the screens printed so far."""
    return ctx.console.export_text(clear=False)


def color_ctx(answers: Sequence[Any] = (), runtime: Any = None, **kwargs: Any) -> tuple[Context, ScriptedReader]:
    """Like ``make_ctx`` but the console writes real ANSI colours (a terminal), so a test can see the styles."""
    from rich.console import Console

    from src.ui.console import THEME

    console = Console(
        file=io.StringIO(), theme=THEME, force_terminal=True, color_system="standard", width=100, highlight=False,
        emoji=False, soft_wrap=False,
    )
    reader = ScriptedReader(answers)
    ctx = Context(
        console=console, prompter=Prompter(console, reader), runtime_factory=lambda: runtime, plain=False,
        interactive=False, **kwargs,
    )
    return ctx, reader


def raw_output(ctx: Context) -> str:
    """Everything printed so far, escape codes included."""
    return ctx.console.file.getvalue()  # type: ignore[union-attr]


def style_code(style: str) -> str:
    """The ANSI start code of a theme style (``"\\x1b[1;36m"`` for ``key``), the way ``color_ctx`` prints it."""
    from rich.console import Console

    from src.ui.console import THEME

    console = Console(file=io.StringIO(), theme=THEME, force_terminal=True, color_system="standard", highlight=False)
    console.print("X", style=style, end="")
    return console.file.getvalue().split("X")[0]  # type: ignore[union-attr]


RESET = "\x1b[0m"
