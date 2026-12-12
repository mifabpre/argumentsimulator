"""Domain models: defaults, validation bounds, round trips and unknown-field survival."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.domain.briefing import Briefing, BriefingSet, FieldSource, Run
from src.domain.debate import DebateConfig, DebateRecord, Outcome
from src.domain.events import Event, EventType
from src.domain.overrides import AgentOverride, OverrideSet
from src.domain.persona import check_persona
from src.domain.situation import Situation
from src.domain.stance import (
    from_signed_score,
    parse_confidence,
    signed_score,
    try_normalize_stance,
)


def test_debate_config_defaults_match_the_plan() -> None:
    config = DebateConfig()
    assert (config.min_turns_per_agent, config.max_rounds, config.plenary) == (5, 3, False)
    assert config.max_parallel_pairs == 1 and config.verbosity_base_chars == 300


@pytest.mark.parametrize("field", ["min_turns_per_agent", "max_rounds", "max_parallel_pairs"])
def test_debate_config_bounds(field: str) -> None:
    with pytest.raises(ValidationError):
        DebateConfig(**{field: 0})
    with pytest.raises(ValidationError):
        DebateConfig(**{field: 99})


def test_a_failed_briefing_carries_no_stance() -> None:
    briefing = Briefing(agent="a", status="failed", error="boom")
    assert briefing.initial_stance is None and briefing.initial_confidence is None
    assert not briefing.ok


def test_briefing_confidence_is_bounded() -> None:
    with pytest.raises(ValidationError):
        Briefing(agent="a", initial_confidence=101)


def test_briefing_set_roundtrip_keeps_sources_and_unknown_fields() -> None:
    briefing = Briefing(
        agent="a", opinion="o", initial_stance="a favor", initial_confidence=70,
        sources={"opinion": FieldSource.LLM, "stance": FieldSource.OVERRIDE}, futuro=1,
    )
    restored = BriefingSet.model_validate(
        BriefingSet(run_id="r001", briefings={"a": briefing}).model_dump(mode="json")
    )
    assert restored.briefings["a"].sources["stance"] == FieldSource.OVERRIDE
    assert restored.briefings["a"].model_dump(mode="json")["futuro"] == 1


def test_override_completeness_and_emptiness() -> None:
    assert AgentOverride().empty and not AgentOverride().complete
    assert not AgentOverride(stance="a favor").empty
    assert AgentOverride(stance="en contra", confidence=0, opinion="x").complete
    with pytest.raises(ValidationError):
        AgentOverride(stance="quizás")
    with pytest.raises(ValidationError):
        AgentOverride(confidence=120)
    assert OverrideSet().for_agent("zz").empty


def test_situation_defaults() -> None:
    situation = Situation(slug="s")
    assert situation.schema_version == 2 and situation.current_run_id is None
    assert situation.debate_defaults.min_turns_per_agent == 5


def test_a_debate_record_is_self_contained_and_roundtrips(persona_payload) -> None:
    persona = check_persona(persona_payload()).persona
    record = DebateRecord(
        debate_id="20261212T101530123456Z-a3f9", situation_slug="s", run_id="r001",
        personas={persona.slug: persona},
        briefings={"x": Briefing(agent="x")},
        outcome=Outcome(label="empate"),
    )
    restored = DebateRecord.model_validate_json(record.model_dump_json())
    assert restored.personas[persona.slug].name == persona.name
    assert restored.outcome and restored.outcome.label == "empate"
    assert restored.status == "running" and restored.schema_version == 2


def test_run_reason_is_restricted() -> None:
    assert Run(run_id="r001", reason="rerun").reason == "rerun"
    with pytest.raises(ValidationError):
        Run(run_id="r001", reason="otra")


def test_event_types_are_the_plan_vocabulary() -> None:
    event = Event(seq=1, ts="2026-12-12T10:00:00.000Z", type="turn_finished", data={"a": 1})
    assert event.type is EventType.TURN_FINISHED
    assert len(EventType) == 40


@pytest.mark.parametrize(
    ("value", "expected"),
    [("a favor", "a favor"), ("Abstención", "abstencion"), ("quizás", None), (None, None), (3, None)],
)
def test_strict_stance_parsing_does_not_invent_an_abstention(value, expected) -> None:
    assert try_normalize_stance(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"), [(72, 72), ("72%", 72), (150, 100), (-3, 0), ("nada", None), (None, None), (True, None)]
)
def test_parse_confidence_distinguishes_missing_from_numbers(value, expected) -> None:
    assert parse_confidence(value) == expected


def test_signed_score_roundtrip() -> None:
    assert signed_score("en contra", 80) == -80 and signed_score("abstencion", 40) == 0
    assert from_signed_score(-80) == ("en contra", 80) and from_signed_score(0) == ("abstencion", 0)
