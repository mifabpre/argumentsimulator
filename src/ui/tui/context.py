"""State shared by every screen: console, prompter and how to open an LLM runtime."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from rich.console import Console

from ...errors import AppError
from .. import console as ui_console
from ..input import Cancelled, Prompter
from ..progress import ServiceProgress


@dataclass
class Context:
    """Everything a screen needs. ``runtime_factory`` returns a NEW runtime on every call."""

    console: Console
    prompter: Prompter
    runtime_factory: Callable[[], Any]
    debate_runtime_factory: Callable[[], Any] | None = None  # optional override for debates only
    demo: bool = False  # --fake: show the MODO DEMO banner on every screen
    plain: bool = False
    interactive: bool = True  # False: no TTY, debates run to the end without a command line
    # Builds a prompt_toolkit session for the live debate screen (tests inject a pipe-backed one).
    session_factory: Callable[[], Any] | None = None
    clock: Callable[[], float] | None = None
    notes: list[str] = field(default_factory=list)

    @contextmanager
    def runtime(self) -> Iterator[Any]:
        runtime = self.runtime_factory()
        try:
            yield runtime
        finally:
            runtime.close()

    def open_debate_runtime(self) -> Any:
        """A NEW runtime for a debate. The caller closes it with ``close_when_stopped``."""
        return (self.debate_runtime_factory or self.runtime_factory)()

    def progress(self, names: dict[str, str] | None = None, verb: str = "está pensando") -> ServiceProgress:
        kwargs: dict[str, Any] = {"names": names, "verb": verb, "plain": self.plain or None}
        if self.clock is not None:
            kwargs["clock"] = self.clock
        return ServiceProgress(self.console, **kwargs)

    def error(self, exc: BaseException) -> None:
        message = exc.message_es if isinstance(exc, AppError) else str(exc)
        ui_console.error(self.console, message)

    def demo_banner(self) -> None:
        """Print the MODO DEMO notice (nothing when not in demo mode)."""
        if self.demo:
            from ...llm.fake import DEMO_BANNER

            ui_console.warn(self.console, f"MODO DEMO · {DEMO_BANNER}")

    def say(self, text: str = "") -> None:
        self.console.print(text, markup=False)

    def menu(self, line: str) -> None:
        """Print a ``key) label · key) label`` line with the keys highlighted."""
        self.console.print(ui_console.menu_text(line))

    def breadcrumb(self, slug: str, step_key: str) -> None:
        """The ``Paso N/5 · Nombre`` header of a workspace step screen."""
        from ...services import situations as situation_service
        from ..render import breadcrumb_text

        try:
            situation = situation_service.get(slug)
            title: str | None = situation.title or situation.slug
        except AppError:
            title = None
        self.console.print(breadcrumb_text(step_key, title))

    def pause(self, message: str = "Pulsa Enter para continuar") -> None:
        """Wait for Enter; Ctrl+C or EOF just continue."""
        try:
            self.prompter.read(f"{message}... ")
        except Cancelled:
            pass


def close_when_stopped(runtime: Any, runner: Any | None) -> threading.Thread | None:
    """Close ``runtime`` once the engine thread is gone; never while it is alive.

    Closes right away when there is no runner or it already stopped. Otherwise a daemon thread
    waits for the worker (a forced exit can leave it inside a model call) and closes afterwards.
    """
    if runner is None or not runner.alive:
        runtime.close()
        return None

    def wait_and_close() -> None:
        runner.join(None)
        runtime.close()

    thread = threading.Thread(target=wait_and_close, name="runtime-closer", daemon=True)
    thread.start()
    return thread


def guarded(ctx: Context, action: Callable[[], Any]) -> Any:
    """Run one screen action: a handled error is shown, Ctrl+C/Back means 'up one level'."""
    try:
        return action()
    except Cancelled:
        ctx.say("Cancelado. Lo que ya estaba guardado se conserva.")
    except AppError as exc:
        ctx.error(exc)
    except KeyboardInterrupt:
        ctx.say("Interrumpido. Lo que ya estaba guardado se conserva.")
    return None
