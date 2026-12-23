"""Personality enforcement and events through the engine."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.domain.debate import DebateConfig
from src.engine.enforcement import TRUNCATION_MARK
from src.storage.debates import DebateStore
from src.storage.paths import DataLayout
from tests.engine_helpers import (
    ScriptedDebate,
    events_of,
    kind_of,
    make_engine,
    make_record,
    run_to_end,
)

ONE = DebateConfig(max_rounds=1, min_turns_per_agent=1)


def test_persuasibility_caps_a_flip_and_emits_confidence_capped() -> None:
    agents = {"ana": ("en contra", 80, 2, 5, 10), "beto": ("a favor", 70, 5, 5, 10)}

    def turn(agent: str, n: int, prompt: str) -> dict[str, Any]:
        return {"stance": "a favor", "confidence": 90} if agent == "ana" else {}

    engine, _, sink = make_engine(ScriptedDebate(agents, turn=turn), make_record(agents, ONE))
    run_to_end(engine)
    turn_ana = next(t for t in engine.record.turns if t.agent == "ana")
    assert (turn_ana.stance, turn_ana.confidence, turn_ana.capped) == ("en contra", 68, True)
    assert (turn_ana.raw_stance, turn_ana.raw_confidence) == ("a favor", 90)
    capped = events_of(sink, "confidence_capped")
    assert capped and capped[0].data["confidence"] == 68
    assert not [e for e in events_of(sink, "stance_changed") if e.data["agent"] == "ana"]


def test_an_open_agent_may_flip_and_the_flip_is_an_event() -> None:
    agents = {"ana": ("en contra", 20, 10, 5, 10), "beto": ("a favor", 70, 5, 5, 10)}

    def turn(agent: str, n: int, prompt: str) -> dict[str, Any]:
        return {"stance": "a favor", "confidence": 20} if agent == "ana" else {}

    engine, _, sink = make_engine(ScriptedDebate(agents, turn=turn), make_record(agents, ONE))
    run_to_end(engine)
    turn_ana = next(t for t in engine.record.turns if t.agent == "ana")
    assert (turn_ana.stance, turn_ana.confidence, turn_ana.capped) == ("a favor", 20, False)
    changes = [e for e in events_of(sink, "stance_changed") if e.data["agent"] == "ana"]
    assert changes and changes[0].data["from_stance"] == "en contra" and changes[0].data["to_stance"] == "a favor"
    assert not events_of(sink, "confidence_capped")


def test_the_next_prompt_tells_the_agent_its_effective_position_when_capped() -> None:
    agents = {"ana": ("en contra", 80, 2, 5, 10), "beto": ("a favor", 70, 5, 5, 10)}

    def turn(agent: str, n: int, prompt: str) -> dict[str, Any]:
        return {"stance": "a favor", "confidence": 90} if agent == "ana" else {}

    script = ScriptedDebate(agents, turn=turn)
    engine, _, _ = make_engine(script, make_record(agents, DebateConfig(max_rounds=1, min_turns_per_agent=2)))
    run_to_end(engine)
    second = script.prompts_of("ana", "turn")[1]
    assert "en contra, confianza 68" in second and "limitado" in second


def test_an_unknown_stance_keeps_the_previous_one_with_a_warning() -> None:
    def turn(agent: str, n: int, prompt: str) -> dict[str, Any]:
        return {"stance": "quizá"} if agent == "ana" else {}

    engine, _, sink = make_engine(ScriptedDebate(turn=turn), make_record(config=ONE))
    run_to_end(engine)
    turn_ana = next(t for t in engine.record.turns if t.agent == "ana")
    assert (turn_ana.stance, turn_ana.confidence) == ("a favor", 80)
    assert [e for e in events_of(sink, "protocol_warning") if e.data["agent"] == "ana"]


def test_verbosity_one_corrective_call_then_truncation() -> None:
    agents = {"ana": ("a favor", 80, 5, 5, 0), "beto": ("en contra", 70, 5, 5, 10)}
    long_text = "Una frase corta. " + "palabra " * 90  # about 700 chars
    medium = "Primera frase completa. " + "otra palabra " * 30  # about 400 chars, still over 300

    def turn(agent: str, n: int, prompt: str) -> Any:
        if agent != "ana":
            return {}
        return {"argument": medium if n < 0 else long_text}

    script = ScriptedDebate(agents, turn=turn)
    engine, runtime, sink = make_engine(script, make_record(agents, ONE))
    run_to_end(engine)
    ana_turn = next(t for t in engine.record.turns if t.agent == "ana")
    assert ana_turn.retry_used and ana_turn.truncated and len(ana_turn.argument) <= 300
    assert ana_turn.argument.endswith(TRUNCATION_MARK)
    shorten_calls = [p for label, p in runtime.calls if label == "ana" and kind_of(p) == "shorten"]
    assert len(shorten_calls) == 1
    truncated = events_of(sink, "argument_truncated")
    assert truncated and truncated[0].data["limit"] == 300


def test_a_corrective_reply_that_fits_is_used_untruncated() -> None:
    agents = {"ana": ("a favor", 80, 5, 5, 0), "beto": ("en contra", 70, 5, 5, 10)}

    def turn(agent: str, n: int, prompt: str) -> Any:
        if agent == "ana":
            return {"argument": "x" * 700} if n > 0 else {"argument": "corto y bueno."}
        return {}

    engine, _, sink = make_engine(ScriptedDebate(agents, turn=turn), make_record(agents, ONE))
    run_to_end(engine)
    ana_turn = next(t for t in engine.record.turns if t.agent == "ana")
    assert ana_turn.argument == "corto y bueno." and ana_turn.retry_used and not ana_turn.truncated
    assert not events_of(sink, "argument_truncated")


def test_a_red_line_self_report_is_flagged_with_the_persona_text() -> None:
    def turn(agent: str, n: int, prompt: str) -> dict[str, Any]:
        return {"red_line": {"index": 2, "explanation": "cedí en lo innegociable"}} if agent == "ana" else {}

    engine, _, sink = make_engine(ScriptedDebate(turn=turn), make_record(config=ONE))
    run_to_end(engine)
    flagged = events_of(sink, "red_line_flagged")
    assert len(flagged) == 1 and flagged[0].data["agent"] == "ana"
    assert flagged[0].data["flag"]["text"] == "linea roja dos" and flagged[0].data["flag"]["index"] == 2
    ana_turn = next(t for t in engine.record.turns if t.agent == "ana")
    assert ana_turn.red_line_flags[0].explanation == "cedí en lo innegociable"


def test_an_invalid_red_line_index_is_a_warning_plus_a_flag_with_index_zero() -> None:
    def turn(agent: str, n: int, prompt: str) -> dict[str, Any]:
        return {"red_line": {"index": 9}} if agent == "ana" else {}

    engine, _, sink = make_engine(ScriptedDebate(turn=turn), make_record(config=ONE))
    run_to_end(engine)
    assert [e for e in events_of(sink, "protocol_warning") if "9" in e.data["message"]]
    flagged = events_of(sink, "red_line_flagged")
    assert flagged[0].data["flag"]["index"] == 0


def test_no_red_line_flag_without_a_self_report() -> None:
    engine, _, sink = make_engine(record=make_record(config=ONE))
    run_to_end(engine)
    assert not events_of(sink, "red_line_flagged")


def test_the_record_on_disk_contains_every_turn_right_after_it_finishes(data_root: Path) -> None:
    store = DebateStore(DataLayout(data_root))
    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=2))
    engine, _, sink = make_engine(record=record, store=store)
    seen = 0
    while engine.tick():
        loaded = store.load("s", record.debate_id)
        if len(loaded.turns) > seen:
            seen = len(loaded.turns)
            assert loaded.turns[-1].turn_id == engine.record.turns[-1].turn_id
    assert seen == 8
    final = store.load("s", record.debate_id)
    assert final.status == "completed" and final.outcome is not None and final.event_count == sink.seq


def test_the_event_log_and_the_audit_log_are_written(data_root: Path) -> None:
    store = DebateStore(DataLayout(data_root))
    record = make_record(config=ONE)
    engine, _, sink = make_engine(record=record, store=store)
    run_to_end(engine)
    events = store.load_events("s", record.debate_id)
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    assert len(events) == sink.seq and events[0].type.value == "debate_started"
    llm_log = DataLayout(data_root).debate_llm_file("s", record.debate_id)
    lines = [json.loads(line) for line in llm_log.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 4 + 4 + 4 and {"agent", "kind", "prompt", "reply", "error", "duration_ms"} <= set(lines[0])


def test_a_crash_inside_a_tick_leaves_a_loadable_record(data_root: Path) -> None:
    store = DebateStore(DataLayout(data_root))
    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=2))
    engine, _, _ = make_engine(record=record, store=store)
    for _ in range(4):
        engine.tick()
    engine.interrupt(failed=True, reason="boom")
    loaded = store.load("s", record.debate_id)
    assert loaded.status == "failed" and len(loaded.turns) >= 2
