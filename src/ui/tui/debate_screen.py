"""Step 4 (Debate): live panel plus a command line that works while the engine runs.

The engine stays UI-agnostic: a drain thread folds the runner's event queue into a
``DebateView`` and the panel is drawn from it. The panel lives in the prompt_toolkit bottom
toolbar (refreshed 4 times a second), so typing and live updates never fight over the cursor;
commands are sent to the runner through ``runner.send``.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from dataclasses import dataclass

from rich import box
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from ...domain.stance import display_stance
from ...engine import commands
from ...engine.commands import Command
from ...engine.runner import EngineRunner
from ...errors import AppError
from ...services import debates as debate_service
from ...services import situations as situation_service
from .. import texts
from ..console import agent_styles, help_text, keys_text
from ..input import Cancelled
from ..plain import (
    COMMAND_ALIASES,
    UsageError,
    parse_command,
    run_plain,
    split_character,
    split_line,
)
from ..render import (
    DebateView,
    agent_name_text,
    debate_panel,
    render_to_ansi,
    vote_table,
)
from .context import Context, close_when_stopped
from .names import agent_names

# The Spanish words first, then the English ones.
COMMAND_NAMES = tuple(
    [words[0] for words in COMMAND_ALIASES.values()] + list(COMMAND_ALIASES)
)
ASK_WORDS = ("ask", "preguntar")
MORE_WORDS = ("more", "mas", "más")
BAR_KEYS = ("p", "d", "g", "v", "s", "?")


@dataclass(frozen=True)
class KeyAction:
    """What a key handler hands back to the main loop (a handler never reads input itself).

    ``key`` is a bar letter (``"p"``, ``"d"``, ``"g"``, ``"v"``, ``"s"``), ``"?"`` for the help, or
    ``"type"`` for Enter on an empty line (the typed command line).
    """

    key: str


class DebateCompleter:
    """Completes command names, agent slugs after ``ask`` and pair numbers after ``more``."""

    def __init__(self, view: DebateView):
        self.view = view

    def words_for(self, text: str) -> list[str]:
        parts = text.split(" ")
        if len(parts) <= 1:
            return list(COMMAND_NAMES)
        head = parts[0].lower().lstrip("/")
        if head in ASK_WORDS and len(parts) == 2:
            return list(self.view.names)
        if head in MORE_WORDS and len(parts) == 2:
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
        self.typing = False  # True for one typed command (Enter on an empty line)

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
        """Run one typed line (Spanish or English word, with or without a leading ``/``).

        Returns False when the screen should close.
        """
        console = self.ctx.console
        word, rest = split_line(line)
        if not word:
            return True
        if word == "help":
            console.print(help_text(texts.debate_help(keys=True)))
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
            if word == "more" and not rest:
                return self._more_by_number()
            command = parse_command(line)
        except UsageError as exc:
            self.ctx.prompter.warn(str(exc))
            return True
        except Cancelled:  # Ctrl+C / EOF / a failed editor while writing a fact or question
            self.ctx.say(texts.DEBATE_CANCELLED)
            return True
        if command is None or isinstance(command, str):
            return True
        if isinstance(command, commands.Close):
            if not self._confirm(texts.DEBATE_CONFIRM_CLOSE):
                return True
            self.send(command)
            self.send(commands.Resume())
            return True
        if isinstance(command, commands.Quit):
            if not self._confirm(texts.DEBATE_CONFIRM_QUIT):
                return True
            self.send(command)
            return True
        if isinstance(command, commands.Vote):
            self.send(command)
            self.send(commands.Resume())
            return True
        if isinstance(command, commands.Pause):
            self.send(command)
            self.ctx.say(texts.DEBATE_PAUSE_ASKED)
            return True
        self.send(command)
        return True

    def _confirm(self, question: str) -> bool:
        """A yes/no that never lets Ctrl+C or EOF escape the screen: cancelling means 'no'."""
        try:
            return self.ctx.prompter.confirm(question)
        except Cancelled:
            return False

    def _text_or_nothing(self, title: str) -> str | None:
        """Ask a free text. ``None`` (with a message) when it is empty."""
        text = self.ctx.prompter.ask_multiline(title)
        if not text or not text.strip():
            self.ctx.say(texts.DEBATE_EMPTY_TEXT)
            return None
        return text

    def _pick_character(self) -> str | None:
        """Numbered list of names (never a slug). ``None`` when there is nobody or the user goes back."""
        names = self.view.names
        if not names:
            self.ctx.say(texts.DEBATE_NO_CHARACTERS)
            return None
        styles = agent_styles(names)
        return self.ctx.prompter.choose(
            texts.DEBATE_ASK_WHO, [(slug, Text(name, style=styles[slug])) for slug, name in names.items()],
            complete_keys=False,
        )

    def _fact_or_ask(self, word: str, rest: str) -> bool:
        if word == "fact":
            text = rest or self._text_or_nothing(texts.DEBATE_ASK_FACT)
            if text:
                self.send(commands.Fact(text))
            return True
        parts = split_character(rest, self.view.names)
        if parts:
            agent = parts[0]
            if agent is None:
                known = ", ".join(self.view.names.values()) or "(todavía no hay personajes)"
                raise UsageError(texts.DEBATE_UNKNOWN_CHARACTER.format(given=rest.split()[0], known=known))
        else:
            agent = self._pick_character()
            if agent is None:
                return True
        text = parts[1] if len(parts) > 1 else self._text_or_nothing(texts.DEBATE_ASK_WHAT)
        if text:
            self.send(commands.Ask(agent, text))
        return True

    def _more_by_number(self) -> bool:
        rows = self.view.current_rows()
        if not rows:
            self.ctx.say(texts.DEBATE_NO_PAIRS)
            return True
        options = [
            (str(row.number), f"{self.view._name(row.agents[0])} y {self.view._name(row.agents[1])}") for row in rows
        ]
        number = self.ctx.prompter.choose(texts.DEBATE_ASK_PAIR, options)
        turns = self.ctx.prompter.ask_int(texts.DEBATE_ASK_MORE_TURNS, 1, 10, 2)
        self.send(commands.More(number, turns))
        return True

    # ------------------------------------------------------------------ keys

    def on_key(self, key: str) -> None:
        """Run one bar key. Questions are asked here, outside the prompt, with the normal prompter."""
        try:
            self._run_key(key)
        except Cancelled:
            self.ctx.say(texts.DEBATE_CANCELLED)

    def _run_key(self, key: str) -> None:
        if key == "?":
            self.ctx.console.print(help_text(texts.debate_help(keys=True)))
        elif key == "p":
            if self.view.state == "en pausa":
                self.send(commands.Resume())
            else:
                self.send(commands.Pause())
                self.ctx.say(texts.DEBATE_PAUSE_ASKED)
        elif key == "d":
            text = self._text_or_nothing(texts.DEBATE_ASK_FACT)
            if text:
                self.send(commands.Fact(text))
        elif key == "g":
            self._fact_or_ask("ask", "")
        elif key == "v":
            if self._confirm(texts.DEBATE_CONFIRM_VOTE):
                self.send(commands.Vote())
                self.send(commands.Resume())
        elif key == "s":
            choice = self.ctx.prompter.choose(texts.DEBATE_EXIT_TITLE, texts.DEBATE_EXIT_OPTIONS, allow_back=False)
            if choice == "quit":
                self.send(commands.Quit())
            elif choice == "close":
                self.send(commands.Close())
                self.send(commands.Resume())

    # ------------------------------------------------------------------ views

    def show_status(self) -> None:
        snap = self.runner.state_snapshot()
        console = self.ctx.console
        state = texts.DEBATE_STATE_ES.get(snap["status"], snap["status"])
        phase = texts.DEBATE_PHASE_ES.get(snap["phase"], snap["phase"])
        console.print(
            texts.status_header(snap["round"], snap["max_rounds"], state, phase)
            + (texts.STATUS_PAUSED_SUFFIX if snap.get("paused") and snap["status"] != "paused" else ""),
            markup=False,
        )
        table = Table(box=box.SIMPLE_HEAD)
        for column in texts.STATUS_PAIR_COLUMNS:
            table.add_column(column)
        names = self.view.names
        for discussion in snap["discussions"]:
            a, b = discussion["agents"]
            done = discussion["turns_done"]
            match = re.match(r"R(\d+)-", discussion["discussion_id"])
            when = f" (vuelta {match.group(1)})" if match else ""
            table.add_row(
                escape(f"{names.get(a, a)} y {names.get(b, b)}{when}"),
                f"{done.get(a, 0)} y {done.get(b, 0)}",
                texts.DISCUSSION_STATE_ES.get(discussion["status"], discussion["status"]),
            )
        console.print(table)
        styles = agent_styles(names)
        stances = Table(box=box.SIMPLE_HEAD)
        for column in texts.STATUS_STANCE_COLUMNS:
            stances.add_column(column)
        for slug, (stance, confidence) in snap["stances"].items():
            stances.add_row(agent_name_text(names.get(slug, slug), styles.get(slug)), f"{display_stance(stance)} {confidence}")
        console.print(stances)

    def show_log(self) -> None:
        for line in self.view.styled_log():
            self.ctx.console.print(line, soft_wrap=True)
        if self.view.saved_path:
            self.ctx.say(texts.DEBATE_SAVED_AT.format(path=self.view.saved_path))

    def key_bar(self, styled: bool = False) -> str:
        """The key bar (P Pausar, or P Seguir while paused). ``styled`` gives it ANSI colours."""
        paused = self.view.state == "en pausa"
        bar = texts.KEY_BAR_PAUSED if paused else texts.KEY_BAR
        if not styled:
            return bar
        return render_to_ansi(keys_text(bar, emphasize="P" if paused else ""), 10_000)

    def toolbar_text(self, width: int, styled: bool = False) -> str:
        """The live panel, then the key bar as the very last line (``styled``: keys in colour, P Seguir stands out)."""
        return render_to_ansi(debate_panel(self.view), max(40, width - 1)) + "\n" + self.key_bar(styled)

    def toolbar(self):
        from prompt_toolkit.application import get_app
        from prompt_toolkit.formatted_text import ANSI

        try:
            width = get_app().output.get_size().columns
        except Exception:  # pragma: no cover - no real terminal
            width = 100
        return ANSI(self.toolbar_text(width, styled=True))

    def prompt_message(self) -> str:
        return texts.DEBATE_TYPING_PROMPT if self.typing else self.view.prompt_text()

    def key_bindings(self):
        """One binding per bar letter (both cases), ``?`` and Enter. They act only on an empty line, in key mode."""
        from prompt_toolkit.application import get_app
        from prompt_toolkit.filters import Condition
        from prompt_toolkit.key_binding import KeyBindings

        bindings = KeyBindings()
        key_mode = Condition(lambda: get_app().current_buffer.text == "" and not self.typing)

        def bind(key: str, action: str) -> None:
            @bindings.add(key, eager=True, filter=key_mode)
            def _(event) -> None:
                event.app.exit(result=KeyAction(action))

        for letter in BAR_KEYS:
            bind(letter, letter)
            bind(letter.upper(), letter)
        bind("enter", "type")
        return bindings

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
            if self._confirm(texts.DEBATE_CONFIRM_QUIT):
                self.send(commands.Quit())
            return
        self.send(commands.Pause())
        self.ctx.say(texts.DEBATE_PAUSED_BY_CTRL_C)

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
            self.ctx.say(texts.DEBATE_STARTED)
            try:
                while True:
                    if not self.runner.alive and self.runner.events.empty():
                        break
                    try:
                        line = session.prompt(
                            self.prompt_message,
                            completer=DebateCompleter(self.view),
                            key_bindings=self.key_bindings(),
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
                    if isinstance(line, KeyAction):
                        if line.key == "type":
                            self.typing = True
                        else:
                            self.on_key(line.key)
                        continue
                    self.typing = False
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
        if self.view.saved_path:
            self.ctx.say(texts.DEBATE_SAVED_AT.format(path=self.view.saved_path))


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

