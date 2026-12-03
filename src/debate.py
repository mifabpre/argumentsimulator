"""Debate state machine, transcript rendering, and persistence."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from . import DEBATES_DIR, brief_path, ensure_dirs, situation_dir
from .models import (
    AgentBriefing,
    DebateRecord,
    Persona,
    Stance,
    Turn,
    Vote,
    display_stance,
)
from .opencode_client import OpencodeError

OUTCOME_VOTE = "a favor"
OUTCOME_VOTE_AGAINST = "en contra"
OUTCOME_NO_CONSENSUS = "sin consenso"
OUTCOME_ABORTED = "abortado"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DebateState:
    """Holds everything the interactive table mutates."""

    def __init__(
        self,
        situation_name: str,
        brief: str,
        personas: list[Persona],
        briefings: dict[str, AgentBriefing],
    ):
        self.situation_name = situation_name
        self.brief = brief
        self.personas = personas
        self.briefings = briefings
        self.slugs: list[str] = [p.slug for p in personas]
        self.turns: list[Turn] = []
        self.votes: list[Vote] = []
        self.injected_facts: list[str] = []
        self.outcome: str = OUTCOME_NO_CONSENSUS
        self._turn_counter = 0

    # ------------------------------------------------------------------ state

    def persona(self, slug: str) -> Persona:
        for persona in self.personas:
            if persona.slug == slug:
                return persona
        raise KeyError(slug)

    def briefing(self, slug: str) -> AgentBriefing:
        return self.briefings[slug]

    def latest_stance(self, slug: str) -> Stance | None:
        for turn in reversed(self.turns):
            if turn.speaker == slug:
                return turn.stance
        return None

    def current_stances(self) -> dict[str, Stance]:
        """Current stance per agent: initial briefing, then most recent turn."""
        stances: dict[str, Stance] = {}
        for slug in self.slugs:
            briefing = self.briefings[slug]
            stances[slug] = Stance(
                stance=briefing.initial_stance,
                confidence=briefing.initial_confidence,
                argument=briefing.opinion,
                reaction="",
            )
        for turn in self.turns:
            stances[turn.speaker] = turn.stance
        return stances

    def record_turn(self, slug: str, stance: Stance) -> Turn:
        self._turn_counter += 1
        round_no = (self._turn_counter - 1) // max(len(self.slugs), 1) + 1
        turn = Turn(
            round=round_no,
            speaker=slug,
            stance=stance,
        )
        self.turns.append(turn)
        return turn

    def next_speaker(self) -> str:
        """Round-robin: the agent who has spoken least, then cast order."""
        spoken: dict[str, int] = {slug: 0 for slug in self.slugs}
        for turn in self.turns:
            spoken[turn.speaker] = spoken.get(turn.speaker, 0) + 1
        minimum = min(spoken.values())
        candidates = [slug for slug in self.slugs if spoken[slug] == minimum]
        for slug in candidates:
            if not self.turns or self.turns[-1].speaker != slug:
                return slug
        return candidates[0]

    def record_vote(self, vote: Vote) -> None:
        self.votes.append(vote)

    # ------------------------------------------------------------------ record

    def to_record(self) -> DebateRecord:
        return DebateRecord(
            situation_name=self.situation_name,
            cast_slugs=list(self.slugs),
            brief=self.brief,
            turns=list(self.turns),
            votes=list(self.votes),
            outcome=self.outcome,
            saved_at=_now_iso(),
            transcript_md=render_transcript(self),
        )

    def save(self) -> Path:
        ensure_dirs()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        target = DEBATES_DIR / f"{self.situation_name}_{stamp}.json"
        target.write_text(
            self.to_record().model_dump_json(indent=2) + "\n",
            encoding="utf-8",
        )
        return target


def load_state(situation_name: str) -> DebateState:
    """Load everything needed to run or replay a debate for a situation."""
    from .briefing import load_briefings

    if not situation_dir(situation_name).exists():
        raise OpencodeError(
            f"La situación '{situation_name}' no existe. Ejecuta 'situation init' primero."
        )
    brief_file = brief_path(situation_name)
    if not brief_file.exists():
        raise OpencodeError(f"No hay brief.md para la situación '{situation_name}'.")
    brief = brief_file.read_text(encoding="utf-8").strip()

    briefings = load_briefings(situation_name)
    personas = [b.persona for b in briefings]
    return DebateState(
        situation_name=situation_name,
        brief=brief,
        personas=personas,
        briefings={b.persona.slug: b for b in briefings},
    )


def render_transcript(state: DebateState) -> str:
    """Render the full debate as markdown."""
    lines: list[str] = []
    lines.append(f"# Debate: {state.situation_name}")
    lines.append("")
    lines.append(f"- Resultado: **{state.outcome}**")
    lines.append(f"- Guardado: {_now_iso()}")
    lines.append(f"- Reparto: {', '.join(state.slugs)}")
    lines.append("")

    if state.brief:
        lines.append("## Brief de la situación")
        lines.append("")
        lines.append(state.brief)
        lines.append("")

    if state.injected_facts:
        lines.append("## Hechos inyectados por el orquestador")
        lines.append("")
        for index, fact in enumerate(state.injected_facts, start=1):
            lines.append(f"{index}. {fact}")
        lines.append("")

    if state.turns:
        lines.append("## Transcripción")
        lines.append("")
        for turn in state.turns:
            persona = state.persona(turn.speaker)
            stance = turn.stance
            lines.append(f"### Ronda {turn.round} — {persona.name} (`{turn.speaker}`)")
            lines.append("")
            lines.append(f"- Postura: **{stance.stance}** (confianza {stance.confidence})")
            lines.append("")
            lines.append(f"**Argumento:** {stance.argument}")
            lines.append("")
            if stance.reaction:
                lines.append(f"**Reacción:** {stance.reaction}")
                lines.append("")

    if state.votes:
        lines.append("## Votos")
        lines.append("")
        lines.append("| Agente | Elección | Nota |")
        lines.append("| --- | --- | --- |")
        for vote in state.votes:
            lines.append(f"| {vote.agent} | {vote.choice} | {vote.note} |")
        lines.append("")

    return "\n".join(lines)


def aggregate_outcome(votes: list[Vote]) -> str:
    """Decide the outcome from the votes by simple majority."""
    counts = {"a favor": 0, "en contra": 0, "abstencion": 0}
    for vote in votes:
        counts[vote.choice] = counts.get(vote.choice, 0) + 1
    if counts["a favor"] > counts["en contra"]:
        return OUTCOME_VOTE
    if counts["en contra"] > counts["a favor"]:
        return OUTCOME_VOTE_AGAINST
    return OUTCOME_NO_CONSENSUS


def print_stance_table(state: DebateState, before: dict[str, Stance] | None = None) -> None:
    """Print the compact stance table, with arrows when confidence moved."""
    current = state.current_stances()
    print("-" * 64)
    print(f"{'slug':<22} | {'postura':<12} | {'confianza':>9} | mov")
    print("-" * 64)
    for slug in state.slugs:
        stance = current[slug]
        marker = ""
        if before is not None and slug in before:
            previous = before[slug].confidence
            if stance.confidence > previous:
                marker = "↑"
            elif stance.confidence < previous:
                marker = "↓"
        print(
            f"{slug:<22} | {display_stance(stance.stance):<12} "
            f"| {stance.confidence:>9} | {marker}"
        )
    print("-" * 64)


def find_latest_record(situation_name: str) -> Path | None:
    ensure_dirs()
    matches = sorted(DEBATES_DIR.glob(f"{situation_name}_*.json"))
    return matches[-1] if matches else None


def load_record(path: Path) -> DebateRecord:
    return DebateRecord.model_validate_json(path.read_text(encoding="utf-8"))


def list_records() -> list[Path]:
    ensure_dirs()
    return sorted(DEBATES_DIR.glob("*.json"))