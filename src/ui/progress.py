"""Status lines for slow LLM calls: spinner plus elapsed time, with n/N progress."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from rich.console import Console, Group
from rich.live import Live
from rich.spinner import Spinner
from rich.text import Text

from . import texts

Clock = Callable[[], float]


def format_elapsed(seconds: float) -> str:
    """``mm:ss`` (``h:mm:ss`` past an hour)."""
    total = max(0, int(seconds))
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


class StatusLine:
    """A label plus the time elapsed since it started; renders as a rich spinner line."""

    def __init__(self, label: str, clock: Clock = time.monotonic):
        self.label = label
        self._clock = clock
        self._start = clock()

    def elapsed(self) -> float:
        return self._clock() - self._start

    def text(self) -> str:
        return f"{self.label}... {format_elapsed(self.elapsed())}"

    def __rich__(self) -> Group:
        return Group(Spinner("dots", text=Text(self.text())))


@contextmanager
def llm_status(
    console: Console,
    label: str,
    clock: Clock = time.monotonic,
    plain: bool | None = None,
) -> Iterator[StatusLine]:
    """Show a status while a slow call runs.

    On a terminal: a spinner with ``mm:ss`` refreshed 4 times a second. Otherwise (plain
    mode, pipes): one line when it starts and one with the duration when it ends.
    """
    status = StatusLine(label, clock)
    use_live = (not plain) if plain is not None else console.is_terminal
    if use_live and console.is_terminal:
        with Live(status, console=console, refresh_per_second=4, transient=True):
            yield status
        console.print(f"{label}: listo ({format_elapsed(status.elapsed())})", markup=False)
        return
    console.print(f"{label}...", markup=False)
    try:
        yield status
    finally:
        console.print(f"{label}: terminado en {format_elapsed(status.elapsed())}", markup=False)


class ServiceProgress:
    """Adapts a service ``progress(index, total, label, phase)`` callback to status lines.

    Use as a context manager so an open status is always closed (also on Ctrl+C).
    """

    def __init__(
        self,
        console: Console,
        names: Mapping[str, str] | None = None,
        verb: str = "está pensando",
        clock: Clock = time.monotonic,
        plain: bool | None = None,
    ):
        self.console = console
        self.names = dict(names or {})
        self.verb = verb
        self._clock = clock
        self._plain = plain
        self._open: Any = None
        self._calm_shown = False
        self.lines: list[str] = []

    def __enter__(self) -> ServiceProgress:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        if self._open is not None:
            manager, self._open = self._open, None
            manager.__exit__(None, None, None)

    def label_for(self, index: int, total: int, label: str) -> str:
        name = self.names.get(label, label)
        return f"[{index}/{total}] {name} {self.verb}"

    def __call__(self, index: int, total: int, label: str, phase: str) -> None:
        self.close()
        text = self.label_for(index, total, label)
        if phase == "start":
            if not self._calm_shown:  # one calm line per job, never a time estimate (R-TXT-6)
                self._calm_shown = True
                self.console.print(texts.PROGRESS_CALM_LINE, markup=False)
            self.lines.append(text)
            manager = llm_status(self.console, text, self._clock, self._plain)
            manager.__enter__()
            self._open = manager
        elif phase == "override":
            name = self.names.get(label, label)
            self.console.print(f"[{index}/{total}] {name}: lo decidiste tú, no hace falta pensar", markup=False)
        elif phase == "failed":
            name = self.names.get(label, label)
            self.console.print(f"[{index}/{total}] {name}: no pudo", markup=False, style="warn")
