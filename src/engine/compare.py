"""Compare two saved debates of one situation. Pure: it reads two records and returns a view model.

No I/O, no LLM, no UI. Like ``engine.replay`` it needs nothing but the records, so it works
after ``cast/`` and ``private/`` are gone. Rows that do not differ are kept (``*_same`` lists,
``AgentComparison.param_same``) so a screen can show them on request.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..domain.debate import DebateRecord, Outcome, Turn, Vote
from ..domain.persona import NUMERIC_PARAMS, PARAM_LABELS_ES, Persona, display_argument_style
from ..domain.relations import kind_label
from ..domain.stance import display_stance

NO_OUTCOME = "sin resultado"
NO_VALUE = "-"
NOT_PRESENT = "no participa"
RED_LINES_LABEL = "líneas rojas"


@dataclass(frozen=True)
class FieldDiff:
    """One row: a field and its text in debate A (``left``) and debate B (``right``)."""

    path: str
    left: str
    right: str
    agent: str = ""  # slug when the row belongs to one agent

    @property
    def differs(self) -> bool:
        return self.left != self.right


@dataclass(frozen=True)
class TrajectoryStep:
    label: str  # "inicial", "R1", "pleno" or "voto"
    stance: str | None
    confidence: int | None

    @property
    def text(self) -> str:
        if self.stance is None:
            return "sin respuesta" if self.label == "voto" else "sin postura"
        confidence = NO_VALUE if self.confidence is None else str(self.confidence)
        return f"{display_stance(self.stance)} {confidence}"

    @property
    def labelled(self) -> str:
        return f"{self.label} {self.text}"


@dataclass(frozen=True)
class OutcomeSummary:
    label: str  # "sin resultado" when the debate has none
    counts: dict[str, int] = field(default_factory=dict)
    weighted: dict[str, int] = field(default_factory=dict)


@dataclass
class AgentComparison:
    agent: str
    name: str
    param_diffs: list[FieldDiff]
    trajectory_left: list[TrajectoryStep]
    trajectory_right: list[TrajectoryStep]
    stance_changes: tuple[int, int]  # (debate A, debate B)
    capped_turns: tuple[int, int]
    red_flags_left: list[str]
    red_flags_right: list[str]
    param_same: list[FieldDiff] = field(default_factory=list)


@dataclass
class DebateComparison:
    left_id: str
    right_id: str
    config_diffs: list[FieldDiff]
    seed: tuple[int, int]  # informative only
    agents_only_left: list[str]
    agents_only_right: list[str]
    briefing_diffs: list[FieldDiff]
    override_diffs: list[FieldDiff]
    relation_diffs: list[FieldDiff]
    outcome_left: OutcomeSummary
    outcome_right: OutcomeSummary
    votes: list[FieldDiff]  # one row per agent: ``left`` and ``right`` are the vote texts
    agents: list[AgentComparison]
    status_left: str = ""
    status_right: str = ""
    names: dict[str, str] = field(default_factory=dict)  # slug -> name, cast order of debate A first
    # Rows that match, per section, for a screen that shows everything.
    config_same: list[FieldDiff] = field(default_factory=list)
    briefing_same: list[FieldDiff] = field(default_factory=list)
    override_same: list[FieldDiff] = field(default_factory=list)
    relation_same: list[FieldDiff] = field(default_factory=list)


# ---------------------------------------------------------------------------- formatting


def _fmt(value: object) -> str:
    if value is None or value == "":
        return NO_VALUE
    if isinstance(value, bool):
        return "sí" if value else "no"
    return str(value)


def counts_text(counts: dict[str, int]) -> str:
    """``a favor: 2, en contra: 1`` with the display spelling of the stances."""
    if not counts:
        return NO_VALUE
    return ", ".join(
        f"{display_stance(key) if key in ('a favor', 'en contra', 'abstencion') else key}: {value}"
        for key, value in counts.items()
    )


def _red_lines_text(persona: Persona) -> str:
    if not persona.red_lines:
        return "(ninguna)"
    return "; ".join(f"{index}) {line}" for index, line in enumerate(persona.red_lines, start=1))


def _param_values(persona: Persona) -> dict[str, str]:
    values = {PARAM_LABELS_ES[name]: str(getattr(persona, name)) for name in NUMERIC_PARAMS}
    values[PARAM_LABELS_ES["argument_style"]] = display_argument_style(persona.argument_style)
    values[RED_LINES_LABEL] = _red_lines_text(persona)
    return values


def _rows(
    left: dict[str, str], right: dict[str, str], agent: str = "", prefix: str = ""
) -> tuple[list[FieldDiff], list[FieldDiff]]:
    """(differing rows, matching rows) over the union of keys, in the order of ``left`` then ``right``."""
    diffs: list[FieldDiff] = []
    same: list[FieldDiff] = []
    for key in [*left, *(k for k in right if k not in left)]:
        row = FieldDiff(prefix + key, left.get(key, NO_VALUE), right.get(key, NO_VALUE), agent)
        (diffs if row.differs else same).append(row)
    return diffs, same


# ---------------------------------------------------------------------------- sections


def _config_values(record: DebateRecord) -> dict[str, str]:
    values = {
        key: _fmt(value) for key, value in record.config.model_dump().items() if key != "seed"
    }
    values["run_id"] = _fmt(record.run_id)
    values["model"] = _fmt(record.model)
    values["demo"] = _fmt(record.demo)
    return values


def _briefing_values(record: DebateRecord, agent: str) -> dict[str, str]:
    briefing = record.briefings.get(agent)
    if briefing is None or briefing.initial_stance is None:
        return {"postura inicial": "sin postura", "confianza inicial": NO_VALUE}
    return {
        "postura inicial": display_stance(briefing.initial_stance),
        "confianza inicial": _fmt(briefing.initial_confidence),
    }


def _override_values(record: DebateRecord, agent: str) -> dict[str, str]:
    override = record.overrides.for_agent(agent)
    unset = "sin fijar"
    return {
        "override de postura": display_stance(override.stance) if override.stance else unset,
        "override de confianza": _fmt(override.confidence) if override.confidence is not None else unset,
        "override de opinión": override.opinion if override.opinion else unset,
    }


def _relation_text(record: DebateRecord, source: str, target: str) -> str:
    relation = record.relations.between(source, target)
    if relation is None:
        return "sin relación"
    text = kind_label(relation.kind)
    return f"{text}: {relation.note}" if relation.note else text


def _relation_pairs(left: DebateRecord, right: DebateRecord) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for record in (left, right):
        for relation in record.relations.relations:
            if relation.pair not in pairs:
                pairs.append(relation.pair)
    return pairs


def _outcome(record: DebateRecord) -> OutcomeSummary:
    outcome: Outcome | None = record.outcome
    if outcome is None or outcome.label is None:
        return OutcomeSummary(NO_OUTCOME)
    return OutcomeSummary(outcome.label, dict(outcome.counts), dict(outcome.weighted))


def _vote_text(vote: Vote | None) -> str:
    if vote is None:
        return "sin voto"
    if vote.status != "ok" or vote.choice is None:
        return "sin respuesta"
    confidence = NO_VALUE if vote.confidence is None else str(vote.confidence)
    return f"{display_stance(vote.choice)} {confidence}"


def _vote_of(record: DebateRecord, agent: str) -> Vote | None:
    return next((v for v in record.votes if v.agent == agent), None)


def _trajectory(record: DebateRecord, agent: str) -> list[TrajectoryStep]:
    """Briefing, then the last discussion turn of each round, then the plenary and the vote."""
    steps: list[TrajectoryStep] = []
    briefing = record.briefings.get(agent)
    if briefing is not None:
        steps.append(TrajectoryStep("inicial", briefing.initial_stance, briefing.initial_confidence))
    mine = [t for t in record.turns if t.agent == agent]
    last_of_round: dict[int, Turn] = {}
    for turn in mine:
        if turn.kind == "discussion":
            last_of_round[turn.round] = turn
    for number in sorted(last_of_round):
        turn = last_of_round[number]
        steps.append(TrajectoryStep(f"R{number}", turn.stance, turn.confidence))
    plenary = [t for t in mine if t.kind == "plenary"]
    if plenary:
        steps.append(TrajectoryStep("pleno", plenary[-1].stance, plenary[-1].confidence))
    vote = _vote_of(record, agent)
    if vote is not None:
        ok = vote.status == "ok" and vote.choice is not None
        steps.append(TrajectoryStep("voto", vote.choice if ok else None, vote.confidence if ok else None))
    return steps


def _stance_changes(record: DebateRecord, agent: str) -> int:
    """Times the effective stance changed between consecutive states (the engine's own rule)."""
    briefing = record.briefings.get(agent)
    previous = briefing.initial_stance if briefing is not None else None
    changes = 0
    for turn in record.turns:
        if turn.agent != agent or turn.stance is None:
            continue
        if previous is not None and turn.stance != previous:
            changes += 1
        previous = turn.stance
    return changes


def _capped(record: DebateRecord, agent: str) -> int:
    return sum(1 for t in record.turns if t.agent == agent and t.capped)


def _red_flags(record: DebateRecord, agent: str) -> list[str]:
    lines: list[str] = []
    for turn in record.turns:
        if turn.agent != agent:
            continue
        for flag in turn.red_line_flags:
            where = f"línea roja {flag.index}" if flag.index else "línea roja (número no válido)"
            text = f"{turn.discussion_id}: {where}" + (f" · {flag.text}" if flag.text else "")
            lines.append(text)
    return lines


# ---------------------------------------------------------------------------- entry point


def compare_records(left: DebateRecord, right: DebateRecord) -> DebateComparison:
    """Compare debate A (``left``) with debate B (``right``). Never mutates either record."""
    common = [a for a in left.personas if a in right.personas]
    only_left = [a for a in left.personas if a not in right.personas]
    only_right = [a for a in right.personas if a not in left.personas]
    names: dict[str, str] = {a: p.name for a, p in left.personas.items()}
    names.update({a: p.name for a, p in right.personas.items() if a not in names})

    config_diffs, config_same = _rows(_config_values(left), _config_values(right))

    briefing_diffs: list[FieldDiff] = []
    briefing_same: list[FieldDiff] = []
    override_diffs: list[FieldDiff] = []
    override_same: list[FieldDiff] = []
    agents: list[AgentComparison] = []
    for agent in common:
        diffs, same = _rows(_briefing_values(left, agent), _briefing_values(right, agent), agent)
        briefing_diffs += diffs
        briefing_same += same
        diffs, same = _rows(_override_values(left, agent), _override_values(right, agent), agent)
        override_diffs += diffs
        override_same += same
        param_diffs, param_same = _rows(
            _param_values(left.personas[agent]), _param_values(right.personas[agent]), agent
        )
        agents.append(
            AgentComparison(
                agent=agent,
                name=names[agent],
                param_diffs=param_diffs,
                param_same=param_same,
                trajectory_left=_trajectory(left, agent),
                trajectory_right=_trajectory(right, agent),
                stance_changes=(_stance_changes(left, agent), _stance_changes(right, agent)),
                capped_turns=(_capped(left, agent), _capped(right, agent)),
                red_flags_left=_red_flags(left, agent),
                red_flags_right=_red_flags(right, agent),
            )
        )

    relation_diffs: list[FieldDiff] = []
    relation_same: list[FieldDiff] = []
    for source, target in _relation_pairs(left, right):
        if source not in names or target not in names:
            continue
        row = FieldDiff(
            f"relación hacia {names[target]}",
            _relation_text(left, source, target),
            _relation_text(right, source, target),
            source,
        )
        (relation_diffs if row.differs else relation_same).append(row)

    votes: list[FieldDiff] = []
    for agent in [*common, *only_left, *only_right]:
        in_left, in_right = agent in left.personas, agent in right.personas
        votes.append(
            FieldDiff(
                "voto",
                _vote_text(_vote_of(left, agent)) if in_left else NOT_PRESENT,
                _vote_text(_vote_of(right, agent)) if in_right else NOT_PRESENT,
                agent,
            )
        )

    return DebateComparison(
        left_id=left.debate_id,
        right_id=right.debate_id,
        config_diffs=config_diffs,
        seed=(left.config.seed, right.config.seed),
        agents_only_left=only_left,
        agents_only_right=only_right,
        briefing_diffs=briefing_diffs,
        override_diffs=override_diffs,
        relation_diffs=relation_diffs,
        outcome_left=_outcome(left),
        outcome_right=_outcome(right),
        votes=votes,
        agents=agents,
        status_left=left.status,
        status_right=right.status,
        names=names,
        config_same=config_same,
        briefing_same=briefing_same,
        override_same=override_same,
        relation_same=relation_same,
    )


__all__ = [
    "AgentComparison",
    "DebateComparison",
    "FieldDiff",
    "OutcomeSummary",
    "TrajectoryStep",
    "compare_records",
    "counts_text",
]
