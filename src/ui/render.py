"""Rich renderables shared by the screens: checklist, tables and the live debate view.

``DebateView`` folds the engine events into a small state (one row per pair discussion, an
event log) so the debate screen only draws it; the engine knows nothing about rendering.
"""

from __future__ import annotations

import functools
import re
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
from ..domain.persona import ARGUMENT_STYLE_ES, PARAM_LABELS_ES
from ..domain.relations import Relation, RelationSet, kind_label
from ..domain.stance import display_stance
from ..engine.compare import DebateComparison, FieldDiff, TrajectoryStep, counts_text
from ..engine.replay import END_REASON_ES, STATUS_ES, conversation_label, describe_event
from ..services.workspace import STEP_LABELS, StepStatus, WorkspaceStatus
from . import scales, texts
from .console import MODERATOR_STYLE, THEME, agent_style, agent_styles
from .texts import (
    STEP_TITLES,
    confidence_phrase,
    detail_text,
    stance_phrase,
    step_reason,
)

STATE_SYMBOL = {"hecho": ("✔", "ok"), "pendiente": ("…", "pending"), "bloqueado": ("✖", "blocked")}
STATE_PLAIN = {"hecho": "[hecho]", "pendiente": "[pendiente]", "bloqueado": "[bloqueado]"}


# --------------------------------------------------------------------------- colors


_MODERATOR_WORD = re.compile(r"\bmoderador\b", re.IGNORECASE)


def styled_log_line(line: str, name_styles: Mapping[str, str]) -> Text:
    """A log/transcript line with each agent name in its style and "moderador" in the moderator style.

    ``name_styles`` maps display name -> theme style. Indented lines (the argument body of a turn)
    stay in the default color so the message itself is easy to read.
    """
    text = Text(line)
    offset = 0
    for part in line.split("\n"):
        if part and not part[0].isspace():
            # Shortest names first so a longer name that contains a shorter one wins.
            # Names under 3 chars are skipped: they would color common words ("A veces").
            for name in sorted((n for n in name_styles if len(n) >= 3), key=len):
                for match in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", part):
                    text.stylize(name_styles[name], offset + match.start(), offset + match.end())
            for match in _MODERATOR_WORD.finditer(part):
                text.stylize(MODERATOR_STYLE, offset + match.start(), offset + match.end())
        offset += len(part) + 1
    return text


def name_styles_for(names: Mapping[str, str]) -> dict[str, str]:
    """Display name -> style, from a slug -> name mapping in cast order."""
    slug_styles = agent_styles(names)
    return {name: slug_styles[slug] for slug, name in names.items()}


def agent_name_text(name: str, style: str | None) -> Text:
    return Text(name, style=style or "")


def breadcrumb_text(step_key: str, situation: str | None = None) -> Text:
    """``Paso 3/5 · Preparación`` plus the whole trail, the current step highlighted and the rest dimmed."""
    keys = [key for key, _ in STEP_LABELS]
    position = keys.index(step_key)
    text = Text()
    if situation:
        text.append(f"{situation} · ", style="title")
    text.append(f"Paso {position + 1}/{len(keys)} · {STEP_TITLES[step_key]}", style="crumb.current")
    text.append("   ")
    for index, key in enumerate(keys):
        if index:
            text.append(" > ", style="crumb.dim")
        text.append(STEP_TITLES[key], style="crumb.current" if index == position else "crumb.dim")
    return text


# --------------------------------------------------------------------------- workspace


def step_lines(step: StepStatus, number: int, names: Mapping[str, str] | None = None) -> list[RenderableType]:
    """The step head plus indented reason/detail lines whose wrapped continuations keep the indent.

    The text is the plain Spanish of ``ui.texts`` (the step titles of the five-step trail); ``names``
    maps a character slug to the name to show.
    """
    names = names or {}
    symbol, style = STATE_SYMBOL[step.state]
    head = Text()
    head.append(f"{number}. ")
    head.append(f"{symbol} {step.state}", style=style)
    head.append(f"  {STEP_TITLES.get(step.key, step.label_es)}", style="bold")
    lines: list[RenderableType] = [head]
    reason = step_reason(step, names)
    if reason:
        lines.append(Padding(Text(reason, style="dim"), (0, 0, 0, 5)))
    for index, raw in enumerate(step.details):
        key, params = step.detail_keys[index] if index < len(step.detail_keys) else ("", {})
        detail = detail_text(key, params, names) or raw
        row = Table.grid(padding=(0, 1))
        row.add_column(width=1, no_wrap=True)
        row.add_column(ratio=1)
        row.add_row(Text("!", style="warn"), Text(detail, style="warn"))
        lines.append(Padding(row, (0, 0, 0, 5)))
    return lines


def workspace_panel(status: WorkspaceStatus, names: Mapping[str, str] | None = None) -> RenderableType:
    """The fixed 5-step checklist with state and reason. The next action shows in the guided panel."""
    names = names or {}
    body: list[RenderableType] = []
    for number, step in enumerate(status.steps, start=1):
        body.extend(step_lines(step, number, names))
    title = f"{status.situation.title or status.situation.slug} · {status.done_count}/{len(status.steps)} pasos"
    return Panel(Group(*body), title=Text(title, style="title"), title_align="left", box=box.ROUNDED)


def persona_table(
    rows: Iterable[tuple[str, str, str, str]],
    title: str = "Tus personajes",
    show_slug: bool = False,
    styles: Mapping[str, str] | None = None,
) -> Table:
    """Rows of ``(slug, name, who, tag)`` as ``Nº · Nombre · Quién es`` (the internal name only on request)."""
    items = list(rows)
    table = Table(title=title, box=box.SIMPLE_HEAD, title_justify="left")
    table.add_column("Nº", justify="right", no_wrap=True)
    if show_slug:
        table.add_column("Slug", no_wrap=True)
    table.add_column("Nombre", no_wrap=True)
    table.add_column("Quién es")
    with_state = any(tag for _, _, _, tag in items)
    if with_state:
        table.add_column("Estado")
    for number, (slug, name, who, tag) in enumerate(items, start=1):
        cells: list[RenderableType] = [Text(str(number), style="key")]
        if show_slug:
            cells.append(Text(slug, style="hint"))
        cells += [agent_name_text(name, (styles or {}).get(slug) or agent_style(slug)), Text(who)]
        if with_state:
            cells.append(Text(tag, style="pending" if tag.startswith("falta") else ""))
        table.add_row(*cells)
    return table


def relations_table(
    relations: RelationSet | Iterable[Relation],
    names: Mapping[str, str],
    title: str = "Cómo se llevan",
) -> Table:
    """``Quién · Relación · Con quién · Nota · Origen`` with the agent styles (cast order of ``names``)."""
    items = relations.relations if isinstance(relations, RelationSet) else list(relations)
    styles = agent_styles(names)
    table = Table(title=title, box=box.SIMPLE_HEAD, title_justify="left")
    for column in ("Quién", "Relación", "Con quién", "Nota", "Origen"):
        table.add_column(column, no_wrap=column != "Nota")
    for relation in items:
        table.add_row(
            agent_name_text(names.get(relation.source, relation.source), styles.get(relation.source)),
            Text(kind_label(relation.kind)),
            agent_name_text(names.get(relation.target, relation.target), styles.get(relation.target)),
            Text(relation.note),
            Text("IA" if relation.origin == "llm" else "tú"),
        )
    return table


def stance_text(stance: str | None, confidence: int | None) -> str:
    if stance is None:
        return "sin postura"
    return f"{display_stance(stance)} {confidence if confidence is not None else '-'}"


# --------------------------------------------------------------------------- results


def vote_table(votes: Sequence[Vote], names: Mapping[str, str]) -> Table:
    """How each character voted, in plain words. A vote that failed shows ``No respondió``."""
    table = Table(title="Cómo votó cada uno", box=box.SIMPLE_HEAD, title_justify="left")
    table.add_column("Personaje", no_wrap=True)
    table.add_column("Voto")
    table.add_column("Seguridad")
    table.add_column("Por qué")
    styles = agent_styles(names)
    for vote in votes:
        name = agent_name_text(names.get(vote.agent, vote.agent), styles.get(vote.agent))
        if vote.status != "ok" or vote.choice is None:
            table.add_row(name, "No respondió", "-", "")
        else:
            table.add_row(name, stance_phrase(vote.choice), confidence_phrase(vote.confidence), escape(vote.note))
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


def record_red_flags(record: DebateRecord, plain: bool = False) -> list[str]:
    """One line per red line crossed. ``plain`` says ``Conversación 1`` instead of the discussion id."""
    names = {slug: persona.name for slug, persona in record.personas.items()}
    lines: list[str] = []
    for turn in record.turns:
        for flag in turn.red_line_flags:
            where = flag.text or ("(no se pudo saber cuál)" if plain else "(número no válido)")
            place = conversation_label(turn.discussion_id, names, None) if plain else turn.discussion_id
            lines.append(f"{names.get(turn.agent, turn.agent)} ({place}): {where}")
    return lines


# --------------------------------------------------------------------------- compare


@dataclass(frozen=True)
class _CompareWords:
    """The words of the comparison tables: the technical ones (CLI) or the plain ones (screens)."""

    field_col: str
    left: str
    right: str
    config: str
    briefing: str
    override: str
    relation: str
    votes: str
    result: str
    only_in: str
    only_title: str
    no_diff: str
    same_agents: str
    agents_none: str
    no_agent_diff: str
    status: str
    official: str
    counts: str
    trajectory: str
    stance_changes: str
    capped: str
    red_flags: str
    friendly: bool = False


_TECHNICAL_WORDS = _CompareWords(
    field_col="Campo", left="Debate A", right="Debate B", config="Configuración", briefing="Briefing",
    override="Overrides", relation="Relaciones", votes="Votos", result="Resultado", only_in="Solo en",
    only_title="Agentes que no están en los dos debates", no_diff="sin diferencias.",
    same_agents="Agentes: los mismos en los dos debates.", agents_none="Ningún agente está en los dos debates.",
    no_agent_diff="Agentes: sin diferencias.", status="Estado", official="Resultado oficial", counts="Recuento",
    trajectory="trayectoria", stance_changes="cambios de postura", capped="turnos limitados",
    red_flags="líneas rojas señaladas",
)
_PLAIN_WORDS = _CompareWords(
    field_col="Qué", left="Primer debate", right="Segundo debate", config="Cómo se configuró",
    briefing="Qué pensaba cada uno al empezar", override="Opiniones que decidiste tú", relation="Cómo se llevaban",
    votes="Cómo votaron", result="Resultado", only_in="Solo en", only_title="Personajes que no están en los dos debates",
    no_diff="no cambia nada.", same_agents="Los personajes son los mismos en los dos debates.",
    agents_none="Ningún personaje está en los dos debates.", no_agent_diff="Los personajes no cambian.",
    status="Cómo terminó", official="Resultado", counts="Votos", trajectory="Cómo fue cambiando de idea",
    stance_changes="Veces que cambió de idea", capped="Veces que se resistió a cambiar más",
    red_flags="Veces que dijo algo que no acepta", friendly=True,
)

# Row labels of the comparison in plain words (the technical labels stay in the CLI).
_PLAIN_PATHS = {
    "min_turns_per_agent": "Veces que habla cada uno", "min_turns_before_early_end": "Veces que habla antes de poder terminar",
    "max_rounds": "Vueltas como máximo", "plenary": "Reunión general", "plenary_turns_per_agent": "Veces que habla en la reunión general",
    "max_parallel_pairs": "Conversaciones a la vez", "persuasibility_base": "Base del cambio de idea",
    "persuasibility_step": "Paso del cambio de idea", "verbosity_base_chars": "Largo base de las respuestas",
    "verbosity_step_chars": "Largo extra de las respuestas", "max_consecutive_failures": "Fallos seguidos que se aguantan",
    "run_id": "Intento", "model": "Inteligencia artificial", "demo": "De prueba",
    "postura inicial": "Si estaba a favor o en contra al empezar", "confianza inicial": "Seguridad al empezar",
    "override de postura": "Postura que decidiste", "override de confianza": "Seguridad que decidiste",
    "override de opinión": "Opinión que decidiste", "persuasibilidad": "Se deja convencer",
    "asertividad": "Cómo defiende su idea", "verbosidad": "Cuánto habla", "emocionalidad": "Cómo razona",
    "estilo argumental": "Cómo convence", "líneas rojas": "Lo que no acepta",
}
_PLAIN_TRAJECTORY = {"inicial": "al empezar", "pleno": "reunión general", "voto": "voto"}
_RED_FLAG = re.compile(r"^R\d+-P(?P<n>\d+): línea roja[^·]*(?: · (?P<text>.*))?$")


def _plain_path(path: str, words: _CompareWords) -> str:
    if not words.friendly:
        return path
    if path in _PLAIN_PATHS:
        return _PLAIN_PATHS[path]
    return path[:1].upper() + path[1:]


_PARAM_BY_LABEL = {label: name for name, label in PARAM_LABELS_ES.items()}
_STYLE_BY_DISPLAY = {display: token.value for token, display in ARGUMENT_STYLE_ES.items()}


def _param_words(path: str, value: str) -> str:
    """A personality value of a comparison row as a word with its number (``poco (3)``), else unchanged."""
    name = _PARAM_BY_LABEL.get(path)
    if name in scales.SCALES and value.isdigit() and 0 <= int(value) <= 10:
        return scales.describe(name, int(value))
    if name == "argument_style":
        return scales.style_phrase(_STYLE_BY_DISPLAY.get(value, "")) or value
    return value


def _plain_value(value: str, words: _CompareWords) -> str:
    """A cell value in plain words (``sin fijar`` is a decision the AI takes)."""
    if words.friendly and value == "sin fijar":
        return "lo decide la IA"
    return value


def _compare_table(title: str, words: _CompareWords = _TECHNICAL_WORDS) -> Table:
    table = Table(title=title, box=box.SIMPLE_HEAD, title_justify="left")
    table.add_column(words.field_col)
    table.add_column(words.left)
    table.add_column(words.right)
    return table


def _compare_row(
    table: Table, label: Text | str, left: str, right: str, show_all: bool, differs: bool | None = None
) -> bool:
    """Add a row when it differs (or ``show_all``). Differences use the ``warn`` style. Returns whether it was added."""
    if differs is None:
        differs = left != right
    if not differs and not show_all:
        return False
    field_cell = Text("≠ " if differs and show_all else ("  " if show_all else ""))
    field_cell.append_text(label if isinstance(label, Text) else Text(label))
    style = "warn" if differs else ""
    table.add_row(field_cell, Text(left, style=style), Text(right, style=style))
    return True


def _diff_label(
    row: FieldDiff, names: Mapping[str, str], styles: Mapping[str, str], words: _CompareWords = _TECHNICAL_WORDS
) -> Text:
    path = _plain_path(row.path, words)
    if not row.agent:
        return Text(path)
    text = agent_name_text(names.get(row.agent, row.agent), styles.get(row.agent))
    text.append(f" · {path}")
    return text


def _agent_label(
    agent: str, names: Mapping[str, str], styles: Mapping[str, str], path: str, words: _CompareWords = _TECHNICAL_WORDS
) -> Text:
    return _diff_label(FieldDiff(path, "", "", agent), names, styles, words)


def _section(
    title: str,
    rows: Sequence[FieldDiff],
    names: Mapping[str, str],
    styles: Mapping[str, str],
    show_all: bool,
    words: _CompareWords = _TECHNICAL_WORDS,
) -> list[RenderableType]:
    table = _compare_table(title, words)
    added = sum(
        _compare_row(
            table, _diff_label(row, names, styles, words), _plain_value(row.left, words), _plain_value(row.right, words),
            show_all, row.differs,
        )
        for row in rows
    )
    return [table] if added else [Text(f"{title}: {words.no_diff}", style="hint")]


def _trajectory_text(steps: Sequence[TrajectoryStep], words: _CompareWords = _TECHNICAL_WORDS) -> str:
    if not steps:
        return "sin datos"
    if not words.friendly:
        return " → ".join(step.labelled for step in steps)
    parts = []
    for step in steps:
        label = _PLAIN_TRAJECTORY.get(step.label) or (
            f"vuelta {step.label[1:]}" if step.label.startswith("R") and step.label[1:].isdigit() else step.label
        )
        if step.stance is None:
            parts.append(f"{label}: " + ("sin respuesta" if step.label == "voto" else "sin postura"))
        else:
            parts.append(f"{label}: {stance_phrase(step.stance)} ({'-' if step.confidence is None else step.confidence})")
    return " → ".join(parts)


def _plain_red_flags(lines: Sequence[str], words: _CompareWords) -> str:
    if not lines:
        return "ninguna"
    if not words.friendly:
        return "\n".join(lines)
    plain: list[str] = []
    for line in lines:
        match = _RED_FLAG.match(line)
        if match is None:
            plain.append(line)
            continue
        text = match.group("text")
        plain.append(f"Conversación {match.group('n')}" + (f": {text}" if text else ""))
    return "\n".join(plain)


def _names_text(slugs: Sequence[str], names: Mapping[str, str], styles: Mapping[str, str]) -> Text:
    text = Text()
    for index, slug in enumerate(slugs):
        if index:
            text.append(", ")
        text.append_text(agent_name_text(names.get(slug, slug), styles.get(slug)))
    return text


def comparison_tables(
    comparison: DebateComparison,
    styles: Mapping[str, str],
    show_all: bool = False,
    friendly: bool = False,
    labels: tuple[str, str] | None = None,
) -> list[RenderableType]:
    """The comparison as ``Campo · Debate A · Debate B`` tables. Only rows that differ unless ``show_all``.

    ``styles`` maps slug -> agent style (the cast order of debate A, see ``agent_styles``). ``friendly`` uses the
    plain words of the screens (no ids, no seed) and ``labels`` names each debate by its date; the CLI keeps the
    technical words.
    """
    c = comparison
    names = c.names
    w = _PLAIN_WORDS if friendly else _TECHNICAL_WORDS
    if friendly:
        first, second = labels or ("", "")
        out: list[RenderableType] = [
            Text(f"{w.left}: {first}".rstrip(": "), style="title"),
            Text(f"{w.right}: {second}".rstrip(": "), style="title"),
            Text(""),
        ]
    else:
        out = [
            Text(f"Debate A: {c.left_id}  ({STATUS_ES.get(c.status_left, c.status_left)})"),
            Text(f"Debate B: {c.right_id}  ({STATUS_ES.get(c.status_right, c.status_right)})"),
            Text(f"Semilla (solo informativo): A {c.seed[0]} · B {c.seed[1]}", style="hint"),
            Text(""),
        ]
    out += _section(w.config, [*c.config_diffs, *(c.config_same if show_all else [])], names, styles, show_all, w)

    if c.agents_only_left or c.agents_only_right:
        table = Table(title=w.only_title, box=box.SIMPLE_HEAD, title_justify="left")
        table.add_column(w.only_in)
        table.add_column("Personajes" if friendly else "Agentes")
        if c.agents_only_left:
            table.add_row(w.left, _names_text(c.agents_only_left, names, styles))
        if c.agents_only_right:
            table.add_row(w.right, _names_text(c.agents_only_right, names, styles))
        out.append(table)
    elif show_all:
        out.append(Text(w.same_agents, style="hint"))

    out += _section(w.briefing, [*c.briefing_diffs, *(c.briefing_same if show_all else [])], names, styles, show_all, w)
    out += _section(w.override, [*c.override_diffs, *(c.override_same if show_all else [])], names, styles, show_all, w)
    if c.relation_diffs or c.relation_same:
        out += _section(w.relation, [*c.relation_diffs, *(c.relation_same if show_all else [])], names, styles, show_all, w)

    result = _compare_table(w.result, w)
    left_o, right_o = c.outcome_left, c.outcome_right
    added = _compare_row(
        result, w.status, STATUS_ES.get(c.status_left, c.status_left), STATUS_ES.get(c.status_right, c.status_right), show_all
    )
    added |= _compare_row(result, w.official, left_o.label, right_o.label, show_all)
    added |= _compare_row(result, w.counts, counts_text(left_o.counts), counts_text(right_o.counts), show_all)
    if not friendly:
        added |= _compare_row(
            result, "Ponderado (solo informativo)", counts_text(left_o.weighted), counts_text(right_o.weighted), show_all
        )
    out.append(result if added else Text(f"{w.result}: {w.no_diff}", style="hint"))
    out += _section(w.votes, c.votes, names, styles, show_all, w)

    agent_tables = 0
    for agent in c.agents:
        table = _compare_table("", w)
        label = functools.partial(_agent_label, agent.agent, names, styles, words=w)
        for row in [*agent.param_diffs, *(agent.param_same if show_all else [])]:
            left, right = (_param_words(row.path, row.left), _param_words(row.path, row.right)) if friendly else (
                row.left, row.right
            )
            _compare_row(table, label(row.path), left, right, show_all)
        _compare_row(
            table, label(w.trajectory), _trajectory_text(agent.trajectory_left, w),
            _trajectory_text(agent.trajectory_right, w), show_all,
        )
        _compare_row(
            table, label(w.stance_changes), str(agent.stance_changes[0]), str(agent.stance_changes[1]), show_all
        )
        _compare_row(table, label(w.capped), str(agent.capped_turns[0]), str(agent.capped_turns[1]), show_all)
        _compare_row(
            table, label(w.red_flags), _plain_red_flags(agent.red_flags_left, w),
            _plain_red_flags(agent.red_flags_right, w), show_all,
        )
        if table.row_count:
            table.title = None
            out.append(Text(""))
            out.append(table)
            agent_tables += 1
    if c.agents and not agent_tables:
        out.append(Text(w.no_agent_diff, style="hint"))
    if not c.agents:
        out.append(Text(w.agents_none, style="warn"))
    return out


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
    moved: dict[str, tuple[tuple[str, int], tuple[str, int]]] = field(default_factory=dict)  # first before, last after
    resisted: set[str] = field(default_factory=set)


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
        self.pairs: dict[str, tuple[str, str]] = {}
        self.saved_path = ""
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
                if before is not None and before[1] is not None and after[1] is not None:
                    first = row.moved[agent][0] if agent in row.moved else before
                    row.moved[agent] = (first, after)
                if turn.get("capped"):
                    row.resisted.add(agent)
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
        if kind == "saved":  # a file path, not news: kept out of the panel, shown by `registro` and at the end
            self.saved_path = str(data.get("path") or "")
            return
        line = describe_event(event, self.names, self.pairs)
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

    def styled_log(self, last: int | None = None) -> list[Text]:
        """``log_lines`` with agent names and the moderator colored."""
        with self._lock:
            styles = name_styles_for(self.names)
        return [styled_log_line(line, styles) for line in self.log_lines(last)]

    def name_styles(self) -> dict[str, str]:
        with self._lock:
            return name_styles_for(self.names)

    def prompt_text(self) -> str:
        with self._lock:
            return texts.DEBATE_KEY_PROMPT.format(round=self.round_no, max=self.max_rounds or self.round_no, state=self.state)

    def header_text(self) -> str:
        with self._lock:
            waiting = self._name(self.waiting) if self.waiting else None
            return texts.panel_header(self.round_no, self.max_rounds, self.state, waiting, self.demo)


def pair_line(view: DebateView, row: PairRow, styles: Mapping[str, str] | None = None) -> Text:
    """One plain sentence for a pair: who talks, how much, who changed their mind, and the marks."""
    styles = styles if styles is not None else agent_styles(view.names)
    a, b = row.agents
    line = Text()
    line.append(view._name(a), style=styles.get(a, ""))
    line.append(" y ")
    line.append(view._name(b), style=styles.get(b, ""))
    line.append(" · " + texts.talked_phrase(row.done.get(a, 0), row.done.get(b, 0), row.budget.get(a, 0)))
    if row.ended:
        line.append(f" · {row.state}")
    elif row.speaking:
        line.append(" · habla ")
        line.append(view._name(row.speaking), style=styles.get(row.speaking, ""))
    for agent in row.agents:
        if agent in row.moved and row.moved[agent][0] != row.moved[agent][1]:
            before, after = row.moved[agent]
            line.append(" · " + texts.changed_mind_phrase(view._name(agent), before, after))
            if agent in row.resisted:
                line.append(" " + texts.MARK_RESISTED)
    if row.red_line:
        line.append(" · " + texts.MARK_RED_LINE)
    if row.wants_end and not row.ended:
        line.append(" · " + texts.MARK_WANTS_END)
    return line


def debate_panel(view: DebateView, log_lines: int = 8) -> RenderableType:
    """Header, one row per pair discussion of the current round, and the last log lines."""
    parts: list[RenderableType] = [Text(view.header_text(), style="title")]
    styles = agent_styles(view.names)
    parts.extend(pair_line(view, row, styles) for row in view.current_rows())
    tail = view.styled_log(log_lines)
    if tail:
        parts.append(Text("Registro", style="hint"))
        parts.extend(tail)
    return Panel(Group(*parts), title="Debate · MODO DEMO" if view.demo else "Debate", title_align="left", box=box.ROUNDED)


def render_to_ansi(renderable: RenderableType, width: int) -> str:
    """Render to an ANSI string (for prompt_toolkit toolbars)."""
    import io

    buffer = io.StringIO()
    console = Console(
        file=buffer, force_terminal=True, width=width, color_system="standard", highlight=False, theme=THEME
    )
    console.print(renderable)
    return buffer.getvalue().rstrip("\n")
