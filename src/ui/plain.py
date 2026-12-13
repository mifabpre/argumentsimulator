"""Plain-text renderer and command loop for the debate (no rich, no prompt_toolkit).

The engine emits events to a queue; this module prints them and, in interactive mode,
turns Ctrl+C into a pause and a ``debate (ronda r, en pausa)>`` prompt for the moderator.
"""

from __future__ import annotations

import queue
from collections.abc import Callable

from .. import ui
from ..domain.events import Event
from ..domain.stance import display_stance
from ..engine import commands
from ..engine.commands import Command
from ..engine.replay import describe_event, event_names
from ..engine.runner import EngineRunner

HELP = """Comandos del moderador:
  resume               reanuda el debate automático
  step                 ejecuta un solo turno y vuelve a la pausa
  more <n> [k]         k turnos más (por defecto 2) para la pareja n de la ronda actual
  fact <texto>         hecho público: lo recibe todo el mundo
  ask <slug> <texto>   pregunta privada a un agente (no cuenta como turno)
  status               estado de la ronda y posturas actuales
  vote                 pasa a la votación (con pleno si está activado)
  close                cierra el debate sin votar (resultado: cerrado)
  q                    salir; se guarda como interrumpido
  help                 esta ayuda"""

_QUIET_AFTER_S = 0.3


class UsageError(ValueError):
    """The command line the moderator typed is not valid (the message is Spanish)."""


def parse_command(line: str) -> Command | str | None:
    """Turn a typed line into a command, ``"status"``/``"help"`` for local ones, or ``None`` if empty."""
    parts = line.strip().split(maxsplit=1)
    if not parts:
        return None
    word = parts[0].lower()
    rest = parts[1].strip() if len(parts) > 1 else ""
    if word in ("resume", "r"):
        return commands.Resume()
    if word == "step":
        return commands.Step()
    if word == "pause":
        return commands.Pause()
    if word == "more":
        tokens = rest.split()
        if not tokens or len(tokens) > 2:
            raise UsageError("Uso: more <n-pareja> [turnos]")
        try:
            turns = int(tokens[1]) if len(tokens) == 2 else 2
        except ValueError:
            raise UsageError(f"'{tokens[1]}' no es un número de turnos.") from None
        return commands.More(tokens[0], turns)
    if word == "fact":
        if not rest:
            raise UsageError("Uso: fact <texto>")
        return commands.Fact(rest)
    if word == "ask":
        sub = rest.split(maxsplit=1)
        if len(sub) < 2:
            raise UsageError("Uso: ask <slug> <texto>")
        return commands.Ask(sub[0], sub[1])
    if word == "vote":
        return commands.Vote()
    if word == "close":
        return commands.Close()
    if word in ("q", "quit", "exit"):
        return commands.Quit()
    if word in ("status", "help"):
        return word
    raise UsageError(f"Comando desconocido '{word}'. Escribe 'help'.")


class PlainRenderer:
    """Prints events as Spanish lines."""

    def __init__(self, out: Callable[[str], None] = print):
        self.out = out
        self.names: dict[str, str] = {}
        self.pairs: dict[str, tuple[str, str]] = {}

    def show(self, event: Event) -> None:
        if event.type.value == "debate_started":
            self.names = event_names([event])
        line = describe_event(event, self.names, self.pairs)
        if line is None:
            return
        kind = event.type.value
        if kind in ("red_line_flagged", "error", "protocol_warning", "session_failed"):
            line = ui.warn(line)
        self.out(line)


def _drain(runner: EngineRunner, renderer: PlainRenderer, until: str | tuple[str, ...] | None = None,
           timeout: float = _QUIET_AFTER_S) -> bool:
    """Print queued events. With ``until``, wait for one of those event types; else stop when quiet."""
    wanted = (until,) if isinstance(until, str) else until
    while True:
        try:
            event = runner.events.get(timeout=timeout if wanted is None else 0.1)
        except queue.Empty:
            if wanted is None or not runner.alive:
                return False
            continue
        renderer.show(event)
        if wanted and event.type.value in wanted:
            return True


def _status_text(runner: EngineRunner, renderer: PlainRenderer) -> str:
    snap = runner.state_snapshot()
    names = renderer.names
    lines = [f"Ronda {snap['round']}/{snap['max_rounds']} · estado: {snap['status']} · fase: {snap['phase']}"]
    for discussion in snap["discussions"]:
        a, b = discussion["agents"]
        done = discussion["turns_done"]
        lines.append(
            f"  {discussion['discussion_id']}: {names.get(a, a)} ({done.get(a, 0)}) y {names.get(b, b)} "
            f"({done.get(b, 0)}) — {discussion['status']}"
        )
    for slug, (stance, confidence) in snap["stances"].items():
        lines.append(f"  {names.get(slug, slug)}: {display_stance(stance)} {confidence}")
    return "\n".join(lines)


def command_loop(
    runner: EngineRunner,
    renderer: PlainRenderer,
    input_fn: Callable[[str], str] = input,
    out: Callable[[str], None] = print,
) -> str:
    """Prompt the moderator while the debate is paused. Returns ``"resume"``, ``"vote"``, ``"close"`` or ``"quit"``."""
    while True:
        snap = runner.state_snapshot()
        prompt = f"debate (ronda {snap['round']}, en pausa)> "
        try:
            line = input_fn(prompt)
        except EOFError:
            runner.send(commands.Quit())
            return "quit"
        except KeyboardInterrupt:
            try:
                answer = input_fn("\n¿Salir del debate? Se guardará como interrumpido (s/N) ")
            except (EOFError, KeyboardInterrupt):
                answer = "s"
            if answer.strip().lower() in ("s", "si", "sí"):
                runner.send(commands.Quit())
                return "quit"
            continue
        try:
            command = parse_command(line)
        except UsageError as exc:
            out(ui.warn(str(exc)))
            continue
        if command is None:
            continue
        if command == "help":
            out(HELP)
            continue
        if command == "status":
            out(_status_text(runner, renderer))
            continue
        assert not isinstance(command, str)
        runner.send(command)
        if isinstance(command, commands.Resume):
            return "resume"
        if isinstance(command, commands.Quit):
            return "quit"
        if isinstance(command, commands.Vote):
            runner.send(commands.Resume())
            return "vote"
        if isinstance(command, commands.Close):
            runner.send(commands.Resume())
            return "close"
        if isinstance(command, commands.Step):
            _drain(runner, renderer, until=("step_done", "error"))
        elif isinstance(command, commands.Ask):
            _drain(runner, renderer, until=("question_answered", "question_failed", "error"))
        else:
            _drain(runner, renderer)


def run_plain(
    runner: EngineRunner,
    interactive: bool = False,
    input_fn: Callable[[str], str] = input,
    out: Callable[[str], None] = print,
) -> int:
    """Print the debate as it happens and return an exit code (0 ok, 1 failed, 130 interrupted by the user)."""
    renderer = PlainRenderer(out)
    interrupted_by_user = False
    while True:
        try:
            event = runner.events.get(timeout=0.1)
        except queue.Empty:
            if not runner.alive and runner.events.empty():
                break
            continue
        except KeyboardInterrupt:
            if not interactive:
                runner.send(commands.Quit())
                interrupted_by_user = True
                continue
            runner.send(commands.Pause())
            out("\nPausando: esperando a que terminen los turnos en curso...")
            _drain(runner, renderer, until="paused")
            if runner.paused:
                action = command_loop(runner, renderer, input_fn, out)
                interrupted_by_user = interrupted_by_user or action == "quit"
            continue
        renderer.show(event)
        if interactive and event.type.value == "paused" and runner.paused:
            action = command_loop(runner, renderer, input_fn, out)
            interrupted_by_user = interrupted_by_user or action == "quit"
    runner.join(5)
    status = runner.engine.record.status
    if interrupted_by_user or status == "interrupted":
        return 130
    return 1 if status == "failed" else 0
