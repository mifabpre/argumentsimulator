"""Builders and a scripted fake debate shared by the engine tests."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from src.domain.briefing import Briefing, FieldSource
from src.domain.debate import DebateConfig, DebateRecord
from src.domain.persona import Persona
from src.engine.engine import DebateEngine, EventSink
from src.llm import prompts
from src.llm.fake import FakeRuntime

# slug -> (stance, confidence, persuasibility, assertiveness, verbosity)
DEFAULT_AGENTS: dict[str, tuple[str, int, int, int, int]] = {
    "ana": ("a favor", 80, 5, 5, 10),
    "beto": ("en contra", 70, 5, 5, 10),
    "carla": ("a favor", 60, 5, 5, 10),
    "dani": ("en contra", 90, 5, 5, 10),
}


def make_record(
    agents: dict[str, tuple[str, int, int, int, int]] | None = None,
    config: DebateConfig | None = None,
    situation: str = "s",
    red_lines: list[str] | None = None,
) -> DebateRecord:
    agents = agents or DEFAULT_AGENTS
    personas: dict[str, Persona] = {}
    briefings: dict[str, Briefing] = {}
    private: dict[str, str] = {}
    for slug, (stance, confidence, persuasibility, assertiveness, verbosity) in agents.items():
        personas[slug] = Persona(
            slug=slug,
            name=slug.title(),
            archetype=f"arquetipo de {slug}",
            values=["libertad", "orden"],
            red_lines=red_lines if red_lines is not None else ["linea roja uno", "linea roja dos"],
            persuasibility=persuasibility,
            assertiveness=assertiveness,
            verbosity=verbosity,
            params_reviewed=True,
        )
        briefings[slug] = Briefing(
            agent=slug,
            opinion=f"OPINION-{slug}",
            initial_stance=stance,
            initial_confidence=confidence,
            sources={k: FieldSource.LLM for k in ("opinion", "stance", "confidence")},
            reviewed=True,
        )
        private[slug] = f"SECRETO-{slug}"
    return DebateRecord(
        debate_id="20261212T101530123456Z-a3f9",
        situation_slug=situation,
        run_id="r001",
        created_at="2026-12-12T10:15:30",
        model="fake/model",
        config=config or DebateConfig(),
        brief="BRIEF-COMPARTIDO",
        private=private,
        personas=personas,
        briefings=briefings,
    )


def kind_of(prompt: str) -> str:
    if prompts.PRIMING_HEADER in prompt:
        return "priming"
    if prompts.VOTE_HEADER in prompt:
        return "vote"
    if prompts.ASK_HEADER in prompt:
        return "ask"
    if prompt.startswith(prompts.CORRECTIVE_TURN_START):
        return "corrective"
    if prompt.startswith(prompts.SHORTEN_START):
        return "shorten"
    if prompts.PLENARY_HEADER in prompt:
        return "plenary"
    return "turn"


class ScriptedDebate:
    """A callable ``(label, prompt, index) -> reply`` that plays plausible agents.

    ``turn`` customises a reply: ``turn(agent, n, prompt) -> dict`` (``n`` counts that agent's
    turn prompts, 1-based). ``votes`` maps an agent to a vote dict, an exception, or a callable.
    """

    def __init__(
        self,
        agents: dict[str, tuple[str, int, int, int, int]] | None = None,
        turn: Callable[[str, int, str], dict[str, Any] | str | BaseException] | None = None,
        votes: dict[str, Any] | None = None,
        answers: dict[str, str] | None = None,
    ):
        self.agents = agents or DEFAULT_AGENTS
        self.turn = turn
        self.votes = votes or {}
        self.answers = answers or {}
        self.turn_counts: dict[str, int] = {}
        self.prompts_by_agent: dict[str, list[tuple[str, str]]] = {}

    def __call__(self, label: str, prompt: str, index: int) -> str:
        kind = kind_of(prompt)
        self.prompts_by_agent.setdefault(label, []).append((kind, prompt))
        if kind == "priming":
            return "listo"
        if kind == "vote":
            choice = self.votes.get(label)
            if isinstance(choice, BaseException):
                raise choice
            if choice is None:
                stance, confidence = self.agents[label][0], self.agents[label][1]
                choice = {"choice": stance, "confidence": confidence, "note": f"nota {label}"}
            return json.dumps(choice)
        if kind == "ask":
            return json.dumps({"answer": self.answers.get(label, f"RESPUESTA-{label}")})
        if kind in ("corrective", "shorten"):
            return self.turn_reply(label, prompt, kind)
        return self.turn_reply(label, prompt, kind)

    def turn_reply(self, label: str, prompt: str, kind: str) -> str:
        if kind == "turn" or kind == "plenary":
            self.turn_counts[label] = self.turn_counts.get(label, 0) + 1
        n = self.turn_counts.get(label, 0)
        stance, confidence = self.agents[label][0], self.agents[label][1]
        base: dict[str, Any] = {
            "stance": stance,
            "confidence": confidence,
            "argument": f"ARG-{label}-{n}",
            "reaction": "",
            "wants_to_end": False,
            "red_line": None,
        }
        if self.turn is not None:
            custom = self.turn(label, n if kind != "shorten" else -n, prompt)
            if isinstance(custom, BaseException):
                raise custom
            if isinstance(custom, str):
                return custom
            base.update(custom)
        return json.dumps(base)

    def prompts_of(self, agent: str, kind: str | None = None) -> list[str]:
        return [p for k, p in self.prompts_by_agent.get(agent, []) if kind is None or k == kind]


def make_engine(
    script: ScriptedDebate | Callable[[str, str, int], str] | None = None,
    record: DebateRecord | None = None,
    store: Any = None,
) -> tuple[DebateEngine, FakeRuntime, EventSink]:
    record = record or make_record()
    script = script or ScriptedDebate()
    runtime = FakeRuntime(script)
    sink = EventSink(
        store, record.situation_slug, record.debate_id
    )
    engine = DebateEngine(record, runtime, sink, store=store, retry_delay_s=0.0, sleep=lambda _s: None)
    return engine, runtime, sink


def run_to_end(engine: DebateEngine, limit: int = 5000) -> None:
    for _ in range(limit):
        if not engine.tick():
            return
    raise AssertionError("the engine did not finish")


def events_of(sink: EventSink, *types: str) -> list[Any]:
    return [e for e in sink.history if not types or e.type.value in types]
