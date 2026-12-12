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
