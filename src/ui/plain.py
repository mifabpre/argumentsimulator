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
from . import texts

# One table for the typed words, in both modes. The key is the English word the engine knows.
COMMAND_ALIASES: dict[str, tuple[str, ...]] = {
    "pause": ("pausar", "pausa"),
    "resume": ("seguir",),
    "step": ("paso",),
    "more": ("mas", "más"),
    "fact": ("dato", "hecho"),
    "ask": ("preguntar",),
    "status": ("estado",),
    "log": ("registro",),
    "vote": ("votar",),
    "close": ("cerrar",),
    "q": ("salir",),
    "help": ("ayuda",),
}
_CANONICAL: dict[str, str] = {
    word: english for english, spanish in COMMAND_ALIASES.items() for word in (english, *spanish)
}
_CANONICAL.update({"?": "help", "r": "resume", "quit": "q", "exit": "q"})
_LOCAL = ("status", "help", "log")

HELP = texts.debate_help(keys=False)

_QUIET_AFTER_S = 0.3


class UsageError(ValueError):
    """The command line the moderator typed is not valid (the message is Spanish)."""


def canonical_word(word: str) -> str:
    """The English command word for a typed word (Spanish or English); unknown words stay as typed."""
    lowered = word.lower()
    return _CANONICAL.get(lowered, lowered)


def split_line(line: str) -> tuple[str, str]:
    """``(canonical word, rest)`` of a typed line. A leading ``/`` (typing mode) is dropped."""
    text = line.strip()
    if text.startswith("/"):
        text = text[1:].lstrip()
    word, _, rest = text.partition(" ")
    return canonical_word(word), rest.strip()


def resolve_character(given: str, names: dict[str, str]) -> str | None:
    """The slug for a typed slug or name (any case); ``None`` if nobody matches."""
    if given in names:
        return given
    lowered = given.strip().lower()
    for slug, name in names.items():
        if lowered in (slug.lower(), name.lower()):
            return slug
    return None


def split_character(rest: str, names: dict[str, str]) -> list[str | None]:
    """Split ``"Ana María hola"`` into ``[slug, "hola"]`` using the longest run of words that names a character.

    ``[]`` when ``rest`` is empty; ``[None, text]`` when no run matches (the first word is the unknown name).
    """
    words = rest.split()
    for count in range(len(words), 0, -1):
        slug = resolve_character(" ".join(words[:count]), names)
        if slug is not None:
            question = " ".join(words[count:])
            return [slug, question] if question else [slug]
    return [None, " ".join(words[1:])] if words else []


def parse_command(line: str) -> Command | str | None:
    """Turn a typed line into a command, a local word, or ``None`` if empty.

    The local words are ``"status"``, ``"help"`` and ``"log"``, plus ``"ask"`` and ``"more"`` when the
    line has no argument (the screen then asks for it with a numbered list).
    """
    word, rest = split_line(line)
    if not word:
        return None
    if word == "resume":
        return commands.Resume()
    if word == "step":
        return commands.Step()
    if word == "pause":
        return commands.Pause()
    if word == "more":
        tokens = rest.split()
        if not tokens:
            return "more"
        if len(tokens) > 2:
            raise UsageError(texts.DEBATE_USAGE_MORE)
        try:
            turns = int(tokens[1]) if len(tokens) == 2 else 2
        except ValueError:
            raise UsageError(f"'{tokens[1]}' no es un número de intervenciones.") from None
        return commands.More(tokens[0], turns)
    if word == "fact":
        if not rest:
            raise UsageError(texts.DEBATE_USAGE_FACT)
        return commands.Fact(rest)
    if word == "ask":
        if not rest:
            return "ask"
        sub = rest.split(maxsplit=1)
        if len(sub) < 2:
            raise UsageError("Uso: preguntar <nombre> <texto>")
        return commands.Ask(sub[0], sub[1])
    if word == "vote":
        return commands.Vote()
    if word == "close":
        return commands.Close()
    if word == "q":
        return commands.Quit()
    if word in _LOCAL:
        return word
    raise UsageError(texts.DEBATE_UNKNOWN_COMMAND.format(word=line.strip().lstrip("/").split(maxsplit=1)[0].lower()))


class PlainRenderer:
    """Prints events as Spanish lines."""

    def __init__(self, out: Callable[[str], None] = print):
        self.out = out
        self.names: dict[str, str] = {}
        self.pairs: dict[str, tuple[str, str]] = {}
        self.lines: list[str] = []

    def show(self, event: Event) -> None:
        if event.type.value == "debate_started":
            self.names = event_names([event])
        line = describe_event(event, self.names, self.pairs)
        if line is None:
            return
        kind = event.type.value
        if kind in ("red_line_flagged", "error", "protocol_warning", "session_failed"):
            line = ui.warn(line)
        self.lines.append(line)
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
    state = texts.DEBATE_STATE_ES.get(snap["status"], snap["status"])
    phase = texts.DEBATE_PHASE_ES.get(snap["phase"], snap["phase"])
    lines = [texts.status_header(snap["round"], snap["max_rounds"], state, phase)]
    for discussion in snap["discussions"]:
        a, b = discussion["agents"]
        done = discussion["turns_done"]
        lines.append(
            f"  {names.get(a, a)} ({done.get(a, 0)}) y {names.get(b, b)} "
            f"({done.get(b, 0)}) — {texts.DISCUSSION_STATE_ES.get(discussion['status'], discussion['status'])}"
        )
    for slug, (stance, confidence) in snap["stances"].items():
        lines.append(f"  {names.get(slug, slug)}: {display_stance(stance)} {confidence}")
    return "\n".join(lines)


def _pick(title: str, labels: list[str], input_fn: Callable[[str], str], out: Callable[[str], None]) -> int | None:
    """A numbered list. Returns the zero-based index, or ``None`` when the moderator cancels (Enter, Ctrl+C, EOF)."""
    out(title)
    for number, label in enumerate(labels, start=1):
        out(f"  {number}) {label}")
    while True:
        try:
            answer = input_fn("> ").strip()
        except (EOFError, KeyboardInterrupt):
            return None
        if not answer:
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(labels):
            return int(answer) - 1
        out(ui.warn(texts.DEBATE_USAGE_PICK))


def _ask_text(prompt: str, input_fn: Callable[[str], str]) -> str:
    try:
        return input_fn(f"{prompt} ").strip()
    except (EOFError, KeyboardInterrupt):
        return ""


def _current_pairs(runner: EngineRunner, names: dict[str, str]) -> tuple[list[str], list[str]]:
    """``(pair numbers, labels)`` of the discussions of the current round."""
    numbers: list[str] = []
    labels: list[str] = []
    for discussion in runner.state_snapshot()["discussions"]:
        if discussion.get("kind", "discussion") != "discussion":
            continue
        a, b = discussion["agents"]
        numbers.append(discussion["discussion_id"].rsplit("-P", 1)[-1])
        labels.append(f"{names.get(a, a)} y {names.get(b, b)}")
    return numbers, labels


def _complete_in_plain(
    word: str, rest: str, runner: EngineRunner, renderer: PlainRenderer, input_fn: Callable[[str], str],
    out: Callable[[str], None],
) -> Command | None | bool:
    """Ask for the missing values of ``ask``/``more``/``fact``. ``False``: not one of those; ``None``: cancelled."""
    names = renderer.names
    if word == "fact" and not rest:
        text = _ask_text(texts.DEBATE_ASK_FACT + ":", input_fn)
        return commands.Fact(text) if text else None
    if word == "more" and not rest:
        numbers, labels = _current_pairs(runner, names)
        if not labels:
            out(ui.warn(texts.DEBATE_NO_PAIRS))
            return None
        index = _pick(texts.DEBATE_ASK_PAIR, labels, input_fn, out)
        if index is None:
            return None
        answer = _ask_text(f"{texts.DEBATE_ASK_MORE_TURNS} [2]", input_fn)
        turns = int(answer) if answer.isdigit() and int(answer) > 0 else 2
        return commands.More(numbers[index], turns)
    if word == "ask":
        sub = split_character(rest, names) if names else rest.split(maxsplit=1)
        slug: str | None
        if not sub:
            if not names:
                out(ui.warn(texts.DEBATE_NO_CHARACTERS))
                return None
            index = _pick(texts.DEBATE_ASK_WHO, list(names.values()), input_fn, out)
            if index is None:
                return None
            slug = list(names)[index]
        else:
            slug = sub[0]
            if slug is None:
                raise UsageError(texts.DEBATE_UNKNOWN_CHARACTER.format(given=rest.split()[0], known=", ".join(names.values())))
        text = sub[1] if len(sub) > 1 else _ask_text(texts.DEBATE_ASK_WHAT, input_fn)
        return commands.Ask(slug, text) if text else None
    return False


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
            word, rest = split_line(line)
            completed = _complete_in_plain(word, rest, runner, renderer, input_fn, out)
            if completed is False:
                command = parse_command(line)
            elif completed is None:
                continue
            else:
                command = completed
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
        if command == "log":
            out("\n".join(renderer.lines) or texts.DEBATE_LOG_EMPTY)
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
