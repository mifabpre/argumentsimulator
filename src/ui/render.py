"""Rich renderables shared by the screens: checklist, tables and the live debate view.

``DebateView`` folds the engine events into a small state (one row per pair discussion, an
event log) so the debate screen only draws it; the engine knows nothing about rendering.
"""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from rich import box
from rich.console import Console, Group, RenderableType
from rich.markup import escape
from rich.padding import Padding
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from ..domain.debate import DebateRecord, Outcome, Vote
from ..domain.events import Event
from ..domain.stance import display_stance
from ..engine.replay import END_REASON_ES, describe_event
from ..services.workspace import StepStatus, WorkspaceStatus

STATE_SYMBOL = {"hecho": ("✔", "ok"), "pendiente": ("…", "pending"), "bloqueado": ("✖", "blocked")}
STATE_PLAIN = {"hecho": "[hecho]", "pendiente": "[pendiente]", "bloqueado": "[bloqueado]"}


# --------------------------------------------------------------------------- workspace


def step_lines(step: StepStatus, number: int) -> list[RenderableType]:
    """The step head plus indented reason/detail lines whose wrapped continuations keep the indent."""
    symbol, style = STATE_SYMBOL[step.state]
    head = Text()
    head.append(f"{number}. ")
    head.append(f"{symbol} {step.state}", style=style)
    head.append(f"  {step.label_es}", style="bold")
    lines: list[RenderableType] = [head]
    if step.reason_es:
        lines.append(Padding(Text(step.reason_es, style="dim"), (0, 0, 0, 5)))
    for detail in step.details:
        row = Table.grid(padding=(0, 1))
        row.add_column(width=1, no_wrap=True)
        row.add_column(ratio=1)
        row.add_row(Text("!", style="warn"), Text(detail, style="warn"))
        lines.append(Padding(row, (0, 0, 0, 5)))
    return lines


def workspace_panel(status: WorkspaceStatus) -> RenderableType:
    """The fixed 5-step pipeline with state, reason and the ONE suggested next action."""
    body: list[RenderableType] = []
    for number, step in enumerate(status.steps, start=1):
        body.extend(step_lines(step, number))
    body.append(Text(""))
    next_line = Text()
    next_line.append("Siguiente paso sugerido: ", style="next")
    next_line.append(status.next_action.label_es, style="bold")
    next_line.append("  (Enter)", style="hint")
    body.append(next_line)
    title = f"{status.situation.title or status.situation.slug} · {status.done_count}/{len(status.steps)} pasos"
    return Panel(Group(*body), title=title, title_align="left", box=box.ROUNDED)


def persona_table(rows: Iterable[tuple[str, str, str, str]], title: str = "Elenco") -> Table:
    """Rows of ``(slug, name, archetype, tag)``."""
    table = Table(title=title, box=box.SIMPLE_HEAD, title_justify="left")
    table.add_column("Slug", no_wrap=True)
    table.add_column("Nombre", no_wrap=True)
    table.add_column("Arquetipo")
    table.add_column("Estado")
    for slug, name, archetype, tag in rows:
        table.add_row(escape(slug), escape(name), escape(archetype), escape(tag))
    return table


def stance_text(stance: str | None, confidence: int | None) -> str:
    if stance is None:
        return "sin postura"
    return f"{display_stance(stance)} {confidence if confidence is not None else '-'}"


# --------------------------------------------------------------------------- results


def vote_table(votes: Sequence[Vote], names: Mapping[str, str]) -> Table:
    table = Table(title="Votos", box=box.SIMPLE_HEAD, title_justify="left")
    table.add_column("Agente", no_wrap=True)
    table.add_column("Voto")
    table.add_column("Confianza", justify="right")
    table.add_column("Nota")
    for vote in votes:
        name = names.get(vote.agent, vote.agent)
        if vote.status != "ok" or vote.choice is None:
            table.add_row(escape(name), "sin respuesta", "-", "")
        else:
            confidence = "-" if vote.confidence is None else str(vote.confidence)
            table.add_row(escape(name), display_stance(vote.choice), confidence, escape(vote.note))
    return table


def _vote_key(key: str) -> str:
    return display_stance(key) if key in ("a favor", "en contra", "abstencion") else key


def outcome_lines(outcome: Outcome | None) -> list[str]:
    if outcome is None or outcome.label is None:
        return ["Resultado: sin resultado (el debate no llegó a votarse)."]
    counts = ", ".join(f"{_vote_key(key)}: {value}" for key, value in outcome.counts.items())
    lines = [f"Resultado oficial: {outcome.label}" + (f" ({counts})" if counts else "")]
    if outcome.weighted:
        weighted = ", ".join(f"{_vote_key(key)}: {value}" for key, value in outcome.weighted.items())
        lines.append(f"Recuento ponderado por confianza (solo informativo): {weighted}")
    return lines


def record_red_flags(record: DebateRecord) -> list[str]:
    names = {slug: persona.name for slug, persona in record.personas.items()}
    lines: list[str] = []
    for turn in record.turns:
        for flag in turn.red_line_flags:
            where = flag.text or "(número no válido)"
            lines.append(f"{names.get(turn.agent, turn.agent)} ({turn.discussion_id}): {where}")
    return lines


# --------------------------------------------------------------------------- live debate


@dataclass
class PairRow:
    discussion_id: str
    number: int
    round: int
    agents: tuple[str, str]
    budget: dict[str, int] = field(default_factory=dict)
    done: dict[str, int] = field(default_factory=dict)
    state: str = "en curso"
    ended: bool = False
    last_move: str = ""
    red_line: bool = False
    wants_end: set[str] = field(default_factory=set)
    speaking: str | None = None


class DebateView:
    """Folds engine events into what the debate screen shows. Thread-safe."""

    def __init__(self, max_rounds: int = 0, log_size: int = 400):
        self.max_rounds = max_rounds
        self.names: dict[str, str] = {}
        self.stances: dict[str, tuple[str, int]] = {}
        self.rows: dict[str, PairRow] = {}
        self.round_no = 0
        self.waiting: str | None = None
        self.state = "preparando"  # preparando | en marcha | pausa solicitada | en pausa | votando | terminado
        self.finished = False
        self.demo = False
        self.outcome_label: str | None = None
        self.log: deque[str] = deque(maxlen=log_size)
        self._lock = threading.Lock()

    # -- folding

    def apply(self, event: Event) -> None:
        with self._lock:
            self._apply(event)

    def _name(self, slug: str) -> str:
        return self.names.get(slug, slug)

    def _apply(self, event: Event) -> None:
        kind = event.type.value
        data = event.data
        if kind == "debate_started":
            self.names = {a["slug"]: a["name"] for a in data["agents"]}
            self.stances = {a["slug"]: (a["stance"], a["confidence"]) for a in data["agents"]}
            self.max_rounds = data.get("config", {}).get("max_rounds", self.max_rounds)
            self.demo = data.get("model") == "demo"
        elif kind == "session_ready" and self.state == "preparando":
            pass
        elif kind == "round_started":
            self.round_no = data["round"]
            self.waiting = data.get("waiting")
            self.state = "en marcha"
        elif kind == "discussion_started":
            number = int(data["discussion_id"].rsplit("-P", 1)[-1])
            agents = tuple(data["agents"])
            self.rows[data["discussion_id"]] = PairRow(
                data["discussion_id"], number, data["round"], agents,  # type: ignore[arg-type]
                budget=dict.fromkeys(agents, data.get("budget", 0)), done=dict.fromkeys(agents, 0),
            )
        elif kind == "turn_started":
            row = self.rows.get(data.get("discussion_id", ""))
            if row is not None:
                row.speaking = data["agent"]
        elif kind == "turn_finished":
            turn = data["turn"]
            row = self.rows.get(turn["discussion_id"])
            agent = turn["agent"]
            before = self.stances.get(agent)
            after = (turn["stance"], turn["confidence"])
            self.stances[agent] = after
            if row is not None:
                row.done[agent] = row.done.get(agent, 0) + 1
                row.speaking = None
                move = f"{self._name(agent)}: "
                if before is not None and before != after:
                    move += f"{display_stance(before[0])} {before[1]}→{display_stance(after[0])} {after[1]}"
                else:
                    move += f"{display_stance(after[0])} {after[1]} (sin cambio)"
                if turn.get("capped"):
                    move += " (limitado)"
                row.last_move = move
                if turn.get("wants_to_end"):
                    row.wants_end.add(agent)
                else:
                    row.wants_end.discard(agent)
        elif kind == "turn_failed":
            row = self.rows.get(data.get("discussion_id", ""))
            if row is not None:
                row.speaking = None
                row.last_move = f"{self._name(data['agent'])}: sin respuesta"
        elif kind == "red_line_flagged":
            for row in self.rows.values():
                if not row.ended and data["agent"] in row.agents:
                    row.red_line = True
        elif kind == "extra_turns_granted":
            row = self.rows.get(data["discussion_id"])
            if row is not None:
                for slug in row.agents:
                    row.budget[slug] = row.budget.get(slug, 0) + data["turns"]
        elif kind == "discussion_ended":
            row = self.rows.get(data["discussion_id"])
            if row is not None:
                row.ended = True
                row.speaking = None
                row.state = f"terminada: {END_REASON_ES.get(data['reason'], data['reason'])}"
        elif kind == "discussion_reopened":
            row = self.rows.get(data["discussion_id"])
            if row is not None:
                row.ended = False
                row.state = "en curso"
        elif kind == "pause_requested":
            self.state = "pausa solicitada"
        elif kind == "paused":
            self.state = "en pausa"
        elif kind == "resumed":
            self.state = "en marcha"
        elif kind == "vote_started":
            self.state = "votando"
        elif kind == "outcome_decided":
            self.outcome_label = data["outcome"].get("label")
        elif kind in ("debate_completed", "debate_closed", "debate_interrupted"):
            self.state = "terminado"
            self.finished = True
        line = describe_event(event, self.names)
        if line is not None:
            self.log.extend(part for part in line.strip("\n").splitlines() if part.strip())

    # -- reading

    def current_rows(self) -> list[PairRow]:
        with self._lock:
            return [row for row in self.rows.values() if row.round == self.round_no]

    def log_lines(self, last: int | None = None) -> list[str]:
        with self._lock:
            lines = list(self.log)
        return lines if last is None else lines[-last:]

    def prompt_text(self) -> str:
        with self._lock:
            return f"ronda {self.round_no} · {self.state}> "

    def header_text(self) -> str:
        with self._lock:
            rounds = f"{self.round_no}/{self.max_rounds}" if self.max_rounds else str(self.round_no)
            text = ("MODO DEMO · " if self.demo else "") + f"Ronda {rounds} · estado: {self.state}"
            if self.waiting:
                text += f" · esperando: {self._name(self.waiting)}"
            if self.state == "pausa solicitada":
                text += " · esperando a que terminen los turnos en curso"
            return text


def pair_table(view: DebateView) -> Table:
    table = Table(box=box.SIMPLE_HEAD, expand=True)
    table.add_column("#", justify="right", no_wrap=True)
    table.add_column("Agentes")
    table.add_column("Turnos", no_wrap=True)
    table.add_column("Estado")
    table.add_column("Último movimiento")
    table.add_column("Marcas", no_wrap=True)
    for row in view.current_rows():
        a, b = row.agents
        names = f"{view._name(a)} y {view._name(b)}"
        turns = f"{row.done.get(a, 0)}/{row.done.get(b, 0)} de {row.budget.get(a, 0)}"
        state = row.state if row.ended else (
            f"habla {view._name(row.speaking)}" if row.speaking else row.state
        )
        marks = []
        if row.red_line:
            marks.append("⚑ línea roja")
        if row.wants_end and not row.ended:
            marks.append("↯ quiere terminar")
        table.add_row(
            str(row.number), escape(names), turns, escape(state), escape(row.last_move), " ".join(marks)
        )
    return table


def debate_panel(view: DebateView, log_lines: int = 8) -> RenderableType:
    """Header, one row per pair discussion of the current round, and the last log lines."""
    parts: list[RenderableType] = [Text(view.header_text(), style="title")]
    if view.rows:
        parts.append(pair_table(view))
    tail = view.log_lines(log_lines)
    if tail:
        parts.append(Text("Registro", style="hint"))
        parts.extend(Text(line) for line in tail)
    return Panel(Group(*parts), title="Debate · MODO DEMO" if view.demo else "Debate", title_align="left", box=box.ROUNDED)


def render_to_ansi(renderable: RenderableType, width: int) -> str:
    """Render to an ANSI string (for prompt_toolkit toolbars)."""
    import io

    buffer = io.StringIO()
    console = Console(file=buffer, force_terminal=True, width=width, color_system="standard", highlight=False)
    console.print(renderable)
    return buffer.getvalue().rstrip("\n")
