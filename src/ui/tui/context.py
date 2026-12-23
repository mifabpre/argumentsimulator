"""State shared by every screen: console, prompter and how to open an LLM runtime."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from rich.console import Console
from rich.text import Text

from ...config import load_config
from ...errors import AppError
from ...services.model_check import HealthMonitor, TrackedRuntime
from ...storage.migration import migrate_legacy
from ...storage.paths import DataLayout
from ...storage.personas import PersonaStore
from .. import console as ui_console
from .. import texts
from ..friendly import ACTION_MIGRATE, friendly
from ..input import Cancelled, EndOfInput, Interrupted, Prompter
from ..progress import ServiceProgress

DEMO_BANNER_TUI = "PRUEBA: las respuestas son inventadas. No vienen de una inteligencia artificial real."
MODEL_DOWN_LINE = (
    "La IA no responde ahora. Puedes escribir temas, editar personajes y ver resultados. "
    "Para crear personajes, preparar o debatir, pide ayuda a quien te lo instaló."
)
MODEL_CHECKING_LINE = "Comprobando que la IA responde..."
MODEL_NEEDED_QUESTION = (
    "Esto necesita la inteligencia artificial, y ahora no responde. "
    "Pide ayuda a quien te lo instaló. ¿Quieres intentarlo igual?"
)
DETAILS_PROMPT = "Pulsa Enter para seguir · D Detalles técnicos"

logger = logging.getLogger(__name__)


def details_prompt() -> Text:
    """``Pulsa Enter para seguir · D Detalles técnicos: `` with the keys highlighted; ``plain`` is the exact prompt."""
    text = Text()
    text.append("Pulsa ", style="hint")
    text.append("Enter", style="key")
    text.append(" para seguir · ", style="hint")
    text.append("D", style="key")
    text.append(" Detalles técnicos", style="hint")
    text.append(": ")
    return text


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
    # The model health (None: no start check). Each real model call updates it.
    health: HealthMonitor | None = None
    # Builds a runtime for an explicit model id (the setup test uses the model being chosen).
    trial_runtime_factory: Callable[[str], Any] | None = None
    # Failed briefings per (situation, agent) in this session: the second failure gets another text.
    briefing_failures: dict[tuple[str, str], int] = field(default_factory=dict)
    # Where an error asked to go next (a ``friendly.ACTION_`` value); the workspace follows it once.
    redirect: str = ""
    # How many topic folders the hub could not read (the first-run text must not say "no topics").
    unreadable_topics: int = 0

    def _tracked(self, runtime: Any) -> Any:
        if self.health is None or self.demo:
            return runtime
        return TrackedRuntime(runtime, self.health)

    @contextmanager
    def runtime(self) -> Iterator[Any]:
        runtime = self._tracked(self.runtime_factory())
        try:
            yield runtime
        finally:
            runtime.close()

    def open_debate_runtime(self) -> Any:
        """A NEW runtime for a debate. The caller closes it with ``close_when_stopped``."""
        return self._tracked((self.debate_runtime_factory or self.runtime_factory)())

    def health_banner(self, hub: bool = False) -> None:
        """The yellow line while the model does not respond; on the hub also the dim 'checking' line."""
        if self.health is None or self.demo:
            return
        state = self.health.state().state
        if state == "failed":
            ui_console.warn(self.console, MODEL_DOWN_LINE)
        elif state == "unknown" and hub:
            ui_console.hint(self.console, MODEL_CHECKING_LINE)

    def require_model(self, action_es: str) -> bool:
        """Before an action that needs the model: warn when the model failed, default answer No.

        ``action_es`` names the action (for the log). With the state ``unknown``, ``ok``,
        ``demo`` or no start check there is no question.
        """
        if self.health is None or self.demo or self.health.state().state != "failed":
            return True
        logger.info("the model is down; asking before: %s", action_es)
        return self.prompter.confirm(MODEL_NEEDED_QUESTION, default=False)

    def progress(self, names: dict[str, str] | None = None, verb: str = "está pensando") -> ServiceProgress:
        kwargs: dict[str, Any] = {"names": names, "verb": verb, "plain": self.plain or None}
        if self.clock is not None:
            kwargs["clock"] = self.clock
        return ServiceProgress(self.console, **kwargs)

    def error(self, exc: BaseException) -> None:
        """Show an error. ``--plain`` prints ``message_es``; the screens print a plain text and a next step."""
        message = exc.message_es if isinstance(exc, AppError) else str(exc)
        if self.plain:
            ui_console.error(self.console, message)
            return
        shown = friendly(exc, self._names_for(exc))
        ui_console.error(self.console, shown.text)
        self.console.print(Text(shown.next_step, style="next"))
        pressed_enter = self.offer_details(
            [shown.details, message, f"Registro: {DataLayout(load_config().data_root).logs_dir / 'argsim.log'}"]
        )
        if pressed_enter:  # Ctrl+C or the end of the input is not a yes: nothing runs
            self._follow(shown.action, exc)

    def _names_for(self, exc: BaseException) -> dict[str, str]:
        """Display names for the characters an error talks about (the slugs it carries in ``params``)."""
        agents = exc.params.get("agents", []) if isinstance(exc, AppError) else []
        if not agents:
            return {}
        store = PersonaStore(DataLayout(load_config().data_root))
        names: dict[str, str] = {}
        for agent in agents:
            try:
                names[agent] = store.load(agent).persona.name
            except AppError:
                continue
        return names

    def _follow(self, action: str, exc: BaseException | None = None) -> None:
        """What Enter does after the message: fix old data now, or ask the workspace to go on."""
        if action == ACTION_MIGRATE:
            slug = exc.params.get("slug") if isinstance(exc, AppError) else None
            try:
                report = migrate_legacy(DataLayout(load_config().data_root), dry_run=False, only=slug)
            except AppError as failure:
                self.error(failure)
                return
            if not report.migrated:
                self.say("No había nada que arreglar.")
            elif slug:
                self.say("Listo. Se arregló el tema. No se borró nada.")
            else:
                self.say("Listo. Se arreglaron todos los temas guardados con una versión anterior. No se borró nada.")
        elif action:
            self.redirect = action

    def offer_details(self, lines: list[str]) -> bool:
        """Wait for Enter; the key D prints the technical lines first.

        Returns True when the user answered (Enter or D), False after Ctrl+C or the end of the input.
        """
        try:
            answer = self.prompter.read_styled(details_prompt())
        except (Cancelled, EndOfInput):
            return False
        if answer.strip().lower() == "d":
            for line in lines:
                if line:
                    self.console.print(Text(line, style="hint"))
        return True

    def demo_banner(self) -> None:
        """Print the demo notice (nothing when not in demo mode)."""
        if self.demo:
            ui_console.warn(self.console, DEMO_BANNER_TUI)

    def say(self, text: str = "") -> None:
        """One message line: status messages ("Guardado...", "Añadido...") take their colour from their first words."""
        self.console.print(ui_console.say_text(text))

    def echo(self, text: str) -> None:
        """User-provided text as it is, with no status colour."""
        self.console.print(Text(text))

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
        self.health_banner()

    def pause(self, message: str = "Pulsa Enter para continuar") -> None:
        """Wait for Enter; Ctrl+C or EOF just continue."""
        try:
            self.prompter.read_styled(Text(f"{message}... ", style="hint"))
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


def went_back(ctx: Context, exc: BaseException) -> None:
    """Say the one back sentence after Ctrl+C. ``b`` and the end of the input go up in silence."""
    if isinstance(exc, Interrupted):
        ctx.say(texts.BACK_LINE)


def guarded(ctx: Context, action: Callable[[], Any]) -> Any:
    """Run one screen action: a handled error is shown, Ctrl+C/Back means 'up one level'."""
    try:
        return action()
    except Cancelled as exc:
        went_back(ctx, exc)
    except AppError as exc:
        ctx.error(exc)
    except KeyboardInterrupt:
        ctx.say("Interrumpido. Lo que ya estaba guardado se conserva.")
    return None
