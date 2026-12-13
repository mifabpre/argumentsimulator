"""Step 4 (Debate): live panel plus a command line that works while the engine runs.

The engine stays UI-agnostic: a drain thread folds the runner's event queue into a
``DebateView`` and the panel is drawn from it. The panel lives in the prompt_toolkit bottom
toolbar (refreshed 4 times a second), so typing and live updates never fight over the cursor;
commands are sent to the runner through ``runner.send``.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

from rich import box
from rich.markup import escape
from rich.table import Table

from ...domain.stance import display_stance
from ...engine import commands
from ...engine.commands import Command
from ...engine.runner import EngineRunner
from ...errors import AppError
from ...services import debates as debate_service
from ...services import situations as situation_service
from .. import texts
from ..console import agent_styles, help_text
from ..input import Cancelled
from ..plain import UsageError, parse_command, run_plain
from ..render import (
    DebateView,
    agent_name_text,
    debate_panel,
    render_to_ansi,
    vote_table,
)
from .context import Context, close_when_stopped
from .names import agent_names

COMMAND_NAMES = ("pause", "resume", "step", "more", "fact", "ask", "status", "help", "vote", "close", "log", "q")

HELP = """Comandos del moderador (funcionan mientras el debate corre):
  pause                pausa cuando terminen los turnos en curso
  resume               reanuda el debate automático
  step                 con el debate en pausa: ejecuta un solo turno
  more <n> [k]         k turnos más (por defecto 2) para la pareja n de la ronda actual
  fact [texto]         hecho público para todos (sin texto: abre el editor)
  ask <slug> [texto]   pregunta privada a un agente (sin texto: abre el editor)
  status               estado completo: parejas y posturas actuales
  log                  todo el registro de eventos
  vote                 pasa a la votación (con pleno si está activado)
  close                cierra el debate sin votar (resultado: cerrado)
  q                    salir; se guarda como interrumpido
  help                 esta ayuda
Ctrl+C: con el debate en marcha lo pausa; en pausa pregunta si quieres salir."""


class DebateCompleter:
    """Completes command names, agent slugs after ``ask`` and pair numbers after ``more``."""

    def __init__(self, view: DebateView):
        self.view = view

    def words_for(self, text: str) -> list[str]:
        parts = text.split(" ")
        if len(parts) <= 1:
            return list(COMMAND_NAMES)
        head = parts[0].lower()
        if head == "ask" and len(parts) == 2:
            return list(self.view.names)
        if head == "more" and len(parts) == 2:
            return [str(row.number) for row in self.view.current_rows()]
        return []

    def get_completions(self, document, complete_event):  # prompt_toolkit Completer protocol
        from prompt_toolkit.completion import Completion

        text = document.text_before_cursor
        word = text.rsplit(" ", 1)[-1]
        for candidate in self.words_for(text):
            if candidate.lower().startswith(word.lower()):
                yield Completion(candidate, start_position=-len(word))

    async def get_completions_async(self, document, complete_event):
        for completion in self.get_completions(document, complete_event):
            yield completion


class DebateScreen:
    """Drives a running debate: renders the view and turns typed lines into runner commands."""

    def __init__(self, ctx: Context, runner: EngineRunner, view: DebateView | None = None):
        self.ctx = ctx
        self.runner = runner
        self.view = view or DebateView(max_rounds=runner.engine.config.max_rounds)
        self.status_text = ""
        self._app = None
        self._stop = threading.Event()
        self._leaving = False

    # ------------------------------------------------------------------ events

    def drain_once(self, timeout: float = 0.1) -> int:
        """Fold queued events into the view. Returns how many were consumed."""
        import queue

        count = 0
        try:
            event = self.runner.events.get(timeout=timeout)
        except queue.Empty:
            return 0
        while True:
            self.view.apply(event)
            count += 1
            try:
                event = self.runner.events.get_nowait()
            except queue.Empty:
                return count

    def _drain_loop(self) -> None:
        while not self._stop.is_set():
            self.drain_once(0.1)
            if self._app is not None:
                try:
                    self._app.invalidate()
                except Exception:  # pragma: no cover - the app may be closing
                    pass
            if not self.runner.alive and self.runner.events.empty():
                break
        self.drain_once(0)
        self._wake()

    def _wake(self) -> None:
        """Close a pending prompt (from the drain thread) once the debate has ended."""
        app = self._app
        if app is None:
            return
        try:
            loop = app.loop
            if loop is not None:
                loop.call_soon_threadsafe(lambda: app.is_running and app.exit(result=""))
        except Exception:  # pragma: no cover - the prompt already closed
            pass

    # ------------------------------------------------------------------ commands

    def send(self, command: Command) -> None:
        self.runner.send(command)

    def handle(self, line: str) -> bool:
        """Run one typed line. Returns False when the screen should close."""
        console = self.ctx.console
        text = line.strip()
        if not text:
            return True
        word, _, rest = text.partition(" ")
        word = word.lower()
        rest = rest.strip()
        if word == "help":
            console.print(help_text(HELP))
            return True
        if word == "status":
            self.show_status()
            return True
        if word == "log":
            self.show_log()
            return True
        try:
            if word in ("fact", "ask"):
                return self._fact_or_ask(word, rest)
            command = parse_command(text)
        except UsageError as exc:
            self.ctx.prompter.warn(str(exc))
            return True
        except Cancelled:  # Ctrl+C / EOF / a failed editor while writing a fact or question
            self.ctx.say("Cancelado: no se envió nada.")
            return True
        if command is None or isinstance(command, str):
            return True
        if isinstance(command, commands.Close):
            if not self._confirm("¿Cerrar el debate sin votar? (resultado: cerrado)"):
                return True
            self.send(command)
            self.send(commands.Resume())
            return True
        if isinstance(command, commands.Quit):
            if not self._confirm("¿Salir del debate? Se guardará como interrumpido"):
                return True
            self.send(command)
            return True
        if isinstance(command, commands.Vote):
            self.send(command)
            self.send(commands.Resume())
            return True
        if isinstance(command, commands.Pause):
            self.send(command)
            self.ctx.say("Pausa solicitada: esperando a que terminen los turnos en curso.")
            return True
        self.send(command)
        return True

    def _confirm(self, question: str) -> bool:
        """A yes/no that never lets Ctrl+C or EOF escape the screen: cancelling means 'no'."""
        try:
            return self.ctx.prompter.confirm(question)
        except Cancelled:
            return False

    def _fact_or_ask(self, word: str, rest: str) -> bool:
        prompter = self.ctx.prompter
        if word == "fact":
            text = rest or prompter.ask_multiline("Dato para todos (lo oirán todos los personajes)")
            if not text:
                self.ctx.say("Texto vacío: no se envió nada.")
                return True
            self.send(commands.Fact(text))
            return True
        parts = rest.split(maxsplit=1)
        if not parts:
            raise UsageError("Uso: ask <slug> [texto]")
        agent = parts[0]
        if agent not in self.view.names:
            known = ", ".join(self.view.names) or "(aún no hay agentes)"
            raise UsageError(f"No conozco al agente '{agent}'. Agentes: {known}.")
        text = parts[1] if len(parts) > 1 else prompter.ask_multiline(f"Pregunta privada para {agent}")
        if not text:
            self.ctx.say("Texto vacío: no se envió nada.")
            return True
        self.send(commands.Ask(agent, text))
        return True

    # ------------------------------------------------------------------ views

    def show_status(self) -> None:
        snap = self.runner.state_snapshot()
        console = self.ctx.console
        console.print(
            f"Ronda {snap['round']}/{snap['max_rounds']} · estado: {snap['status']} · fase: {snap['phase']}"
            + (" · en pausa" if snap.get("paused") else ""),
            markup=False,
        )
        table = Table(box=box.SIMPLE_HEAD)
        table.add_column("Pareja")
        table.add_column("Turnos")
        table.add_column("Estado")
        names = self.view.names
        for discussion in snap["discussions"]:
            a, b = discussion["agents"]
            done = discussion["turns_done"]
            table.add_row(
                escape(f"{discussion['discussion_id']}: {names.get(a, a)} y {names.get(b, b)}"),
                f"{done.get(a, 0)}/{done.get(b, 0)}",
                discussion["status"],
            )
        console.print(table)
        styles = agent_styles(names)
        stances = Table(box=box.SIMPLE_HEAD)
        stances.add_column("Personaje")
        stances.add_column("Postura actual")
        for slug, (stance, confidence) in snap["stances"].items():
            stances.add_row(agent_name_text(names.get(slug, slug), styles.get(slug)), f"{display_stance(stance)} {confidence}")
        console.print(stances)

    def show_log(self) -> None:
        for line in self.view.styled_log():
            self.ctx.console.print(line, soft_wrap=True)

    def toolbar(self):
        from prompt_toolkit.application import get_app
        from prompt_toolkit.formatted_text import ANSI

        try:
            width = get_app().output.get_size().columns
        except Exception:  # pragma: no cover - no real terminal
            width = 100
        return ANSI(render_to_ansi(debate_panel(self.view), max(40, width - 1)))

    # ------------------------------------------------------------------ main loop

    def _make_session(self):
        if self.ctx.session_factory is not None:
            return self.ctx.session_factory()
        from prompt_toolkit import PromptSession
        from prompt_toolkit.history import InMemoryHistory

        return PromptSession(history=InMemoryHistory())

    def _on_interrupt(self) -> None:
        """Ctrl+C: running -> pause; paused (or already pausing) -> offer to leave."""
        if self.view.state in ("en pausa", "pausa solicitada"):
            if self._confirm("¿Salir del debate? Se guardará como interrumpido"):
                self.send(commands.Quit())
            return
        self.send(commands.Pause())
        self.ctx.say("Pausa solicitada: esperando a que terminen los turnos en curso. Ctrl+C otra vez para salir.")

    def run(self) -> str:
        """Block until the debate ends. Returns the final record status.

        Raises ``NoConsoleScreenBufferError`` BEFORE consuming any event when the host is not
        a real console, so the caller can fall back to the plain renderer.
        """
        from contextlib import ExitStack

        from prompt_toolkit.application import create_app_session
        from prompt_toolkit.patch_stdout import patch_stdout
        from prompt_toolkit.styles import Style

        style = Style.from_dict({"bottom-toolbar": "noreverse", "bottom-toolbar.text": "noreverse"})
        with ExitStack() as stack:
            session = self._make_session()
            stack.enter_context(create_app_session(input=session.app.input, output=session.app.output))
            stack.enter_context(patch_stdout(raw=True))
            drain = threading.Thread(target=self._drain_loop, name="debate-ui", daemon=True)
            drain.start()
            self.ctx.say("Debate en marcha. Escribe 'help' para ver los comandos.")
            try:
                while True:
                    if not self.runner.alive and self.runner.events.empty():
                        break
                    try:
                        line = session.prompt(
                            lambda: self.view.prompt_text(),
                            completer=DebateCompleter(self.view),
                            bottom_toolbar=self.toolbar,
                            refresh_interval=0.25,
                            style=style,
                            pre_run=self._arm,
                        )
                    except KeyboardInterrupt:
                        self._on_interrupt()
                        continue
                    except EOFError:
                        if self.runner.alive:
                            self.send(commands.Quit())
                        line = ""
                    except Cancelled:
                        line = ""
                    if line.strip() and not self.handle(line):
                        break
                    if not self.runner.alive:
                        break
            finally:
                self._stop.set()
                try:
                    self.stop_engine()
                finally:
                    drain.join(2)
                self.drain_once(0)
                self._app = None
        return self.runner.engine.record.status

    def stop_engine(self) -> None:
        """Leave with the engine stopped, whatever the way out (q, Ctrl+C, EOF, exception).

        Asks the worker to quit and waits for the in-flight model call; a second Ctrl+C forces
        the exit: the record is saved as interrupted and the worker's late writes are dropped.
        """
        runner = self.runner
        if not runner.alive:
            return
        if not runner.engine.finished:
            runner.send(commands.Quit())
        announced = False
        while True:
            try:
                if runner.join(0.5):
                    return
                if not announced:
                    announced = True
                    self.ctx.say("Esperando a que termine el turno en curso… (Ctrl+C otra vez para forzar)")
            except KeyboardInterrupt:
                runner.force_stop()
                self.ctx.say("Salida forzada: el debate se guardó como interrumpido.")
                return

    def _arm(self) -> None:
        from prompt_toolkit.application import get_app

        self._app = get_app()
        if not self.runner.alive and self.runner.events.empty():
            self._wake()

    # ------------------------------------------------------------------ after the debate

    def summary(self) -> None:
        record = self.runner.engine.record
        names = {slug: persona.name for slug, persona in record.personas.items()}
        console = self.ctx.console
        if record.votes:
            console.print(vote_table(record.votes, names))
        console.print(texts.outcome_sentence(record.outcome, len(record.personas)), markup=False)


def settings_form(ctx: Context, slug: str) -> dict[str, object]:
    """Ask the debate settings with the situation's defaults."""
    defaults = situation_service.get(slug).debate_defaults
    prompter = ctx.prompter
    questions = texts.SETTINGS_QUESTIONS

    def ask_number(key: str, lo: int, hi: int, default: int) -> int:
        question, explanation = questions[key]
        ctx.say(explanation)
        return prompter.ask_int(question, lo, hi, default, help_text=texts.HELP_BY_SCREEN["debate"])

    settings: dict[str, object] = {
        "min_turns_per_agent": ask_number("min_turns_per_agent", 1, 20, defaults.min_turns_per_agent),
        "max_rounds": ask_number("max_rounds", 1, 10, defaults.max_rounds),
    }
    question, explanation = questions["plenary"]
    ctx.say(explanation)
    settings["plenary"] = prompter.confirm(question, default=defaults.plenary)
    settings["min_turns_before_early_end"] = ask_number(
        "min_turns_before_early_end", 1, 20, defaults.min_turns_before_early_end
    )
    settings["max_parallel_pairs"] = ask_number("max_parallel_pairs", 1, 6, defaults.max_parallel_pairs)
    for line in texts.settings_summary(
        int(settings["min_turns_per_agent"]), int(settings["max_rounds"]), bool(settings["plenary"])  # type: ignore[call-overload]
    ):
        ctx.say(line)
    return settings


def run_debate_screen(ctx: Context, runner: EngineRunner) -> int:
    """Show a running debate. Plain mode and non-TTY sessions use the plain renderer."""
    if ctx.plain or not ctx.interactive:
        return run_plain(runner, interactive=ctx.interactive)
    screen = DebateScreen(ctx, runner)
    try:
        status = screen.run()
    except Exception as exc:
        if type(exc).__name__ != "NoConsoleScreenBufferError":
            raise
        ctx.prompter.warn(texts.LIVE_PANEL_UNAVAILABLE)
        return run_plain(runner, interactive=ctx.interactive)
    except KeyboardInterrupt:
        screen.stop_engine()
        status = runner.engine.record.status
    screen.summary()
    return {"interrupted": 130, "failed": 1}.get(status, 0)


def start_debate_flow(ctx: Context, slug: str, start: Callable[..., object] | None = None) -> None:
    """Settings -> confirm if briefings are unreviewed -> prepare -> run the debate screen."""
    ctx.breadcrumb(slug, "debate")
    try:
        if not ctx.require_model("start a debate"):
            return
        settings = settings_form(ctx, slug)
        prepared = debate_service.prepare_debate(slug, settings)
        if prepared.unreviewed:
            names = agent_names(slug)
            who = _and_list([names.get(agent, agent) for agent in prepared.unreviewed])
            if not ctx.prompter.confirm(
                f"Todavía no miraste lo que piensan {who} al empezar. ¿Empezar el debate así?"
            ):
                ctx.say("No se empezó el debate.")
                return
        if prepared.record.config.max_parallel_pairs > 1:
            ctx.prompter.warn("Las conversaciones a la vez todavía no están disponibles: van de una en una.")
        runtime = ctx.open_debate_runtime()
        runner = None
        try:
            runner = debate_service.start_debate(prepared, runtime)
            run_debate_screen(ctx, runner)
        finally:
            close_when_stopped(runtime, runner)
    except Cancelled:
        ctx.say("Cancelado: no se empezó el debate.")
    except AppError as exc:
        ctx.error(exc)


def _and_list(items: list[str]) -> str:
    """``A``, ``A y B`` or ``A, B y C``."""
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " y " + items[-1]


__all__ = ["DebateCompleter", "DebateScreen", "run_debate_screen", "settings_form", "start_debate_flow"]

