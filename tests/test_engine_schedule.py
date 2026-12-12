"""Engine scheduling with the fake runtime: turns, limits, early end, extra turns, rounds, votes."""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.domain.debate import DebateConfig
from src.engine.engine import EngineCommandError
from src.errors import LLMError
from tests.engine_helpers import (
    DEFAULT_AGENTS,
    ScriptedDebate,
    events_of,
    kind_of,
    make_engine,
    make_record,
    run_to_end,
)


def test_four_agents_min_five_three_rounds_exact_call_count() -> None:
    script = ScriptedDebate()
    engine, runtime, _ = make_engine(script)
    run_to_end(engine)
    turns = [t for t in engine.record.turns if t.kind == "discussion"]
    assert len(turns) == 60
    for discussion in engine.record.discussions:
        assert discussion.end_reason == "min_turns"
        assert discussion.turns_done == {a: 5 for a in discussion.agents}
    kinds = [kind_of(prompt) for _, prompt in runtime.calls]
    assert kinds.count("priming") == 4 and kinds.count("vote") == 4 and kinds.count("turn") == 60
    assert len(runtime.calls) == 68
    assert len(engine.record.rounds) == 3 and engine.record.status == "completed"


def test_min_turns_and_rounds_are_configurable() -> None:
    record = make_record(config=DebateConfig(min_turns_per_agent=2, max_rounds=1))
    engine, runtime, _ = make_engine(record=record)
    run_to_end(engine)
    assert len(engine.record.turns) == 8 and len(engine.record.rounds) == 1


def wants(ends: dict[str, set[int]]):
    def turn(agent: str, n: int, prompt: str) -> dict[str, Any]:
        return {"wants_to_end": n in ends.get(agent, set())}

    return turn


def first_discussion_turns(engine: Any) -> list[Any]:
    return [t for t in engine.record.turns if t.discussion_id == "R1-P1"]


def test_both_agents_wanting_to_end_in_consecutive_turns_ends_early() -> None:
    # R1-P1 is ana (opener?) vs beto or dani; every agent asks to end from turn 2 on.
    script = ScriptedDebate(turn=wants({a: {2, 3} for a in DEFAULT_AGENTS}))
    record = make_record(config=DebateConfig(max_rounds=1))
    engine, _, sink = make_engine(script, record)
    run_to_end(engine)
    ended = [d for d in engine.record.discussions if d.end_reason == "agreement"]
    assert len(ended) == 2
    for discussion in ended:
        turns = [t for t in engine.record.turns if t.discussion_id == discussion.discussion_id]
        assert len(turns) < 10 and turns[-1].wants_to_end and turns[-2].wants_to_end
        assert turns[-1].agent != turns[-2].agent
    assert events_of(sink, "end_requested")


def test_early_end_flag_before_the_floor_is_recorded_but_ignored() -> None:
    # Both agents flag on their first turn: the discussion must keep going.
    script = ScriptedDebate(turn=wants({a: {1} for a in DEFAULT_AGENTS}))
    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=4))
    engine, _, sink = make_engine(script, record)
    run_to_end(engine)
    for discussion in engine.record.discussions:
        assert discussion.end_reason == "min_turns"
        turns = [t for t in engine.record.turns if t.discussion_id == discussion.discussion_id]
        assert len(turns) == 8 and turns[0].wants_to_end and turns[1].wants_to_end
    assert events_of(sink, "end_requested")


def test_early_end_counts_once_each_agent_has_had_two_turns() -> None:
    script = ScriptedDebate(turn=wants({a: {2} for a in DEFAULT_AGENTS}))
    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=5))
    engine, _, _ = make_engine(script, record)
    run_to_end(engine)
    for discussion in engine.record.discussions:
        assert discussion.end_reason == "agreement"
        assert discussion.turns_done == {a: 2 for a in discussion.agents}


def test_early_end_floor_is_configurable() -> None:
    script = ScriptedDebate(turn=wants({a: {2, 3} for a in DEFAULT_AGENTS}))
    record = make_record(
        config=DebateConfig(max_rounds=1, min_turns_per_agent=5, min_turns_before_early_end=3)
    )
    engine, _, _ = make_engine(script, record)
    run_to_end(engine)
    for discussion in engine.record.discussions:
        assert discussion.end_reason == "agreement"
        assert discussion.turns_done == {a: 3 for a in discussion.agents}


def test_one_sided_wish_to_end_does_not_end_the_discussion() -> None:
    script = ScriptedDebate(turn=wants({"ana": set(range(1, 20)), "carla": set(range(1, 20))}))
    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=3))
    engine, _, _ = make_engine(script, record)
    run_to_end(engine)
    for discussion in engine.record.discussions:
        pair = set(discussion.agents)
        if pair == {"ana", "beto"} or pair == {"carla", "dani"}:
            assert discussion.end_reason == "min_turns"


def test_a_failed_turn_in_between_is_not_counted_and_blocks_agreement() -> None:
    # beto's first reply is junk twice (turn + corrective), so it is not a real turn.
    calls = {"beto": 0}

    def turn(agent: str, n: int, prompt: str) -> Any:
        if agent == "beto":
            calls["beto"] += 1
            if calls["beto"] <= 2:
                return "esto no es json"
        return {"wants_to_end": True}

    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=3))
    engine, _, sink = make_engine(ScriptedDebate(turn=turn), record)
    run_to_end(engine)
    assert events_of(sink, "turn_failed")
    discussion = next(d for d in engine.record.discussions if "beto" in d.agents)
    beto_turns = [t for t in engine.record.turns if t.agent == "beto" and t.discussion_id == discussion.discussion_id]
    assert beto_turns and beto_turns[0].index_in_discussion >= 1
    assert discussion.turns_done["beto"] == len(beto_turns)


def test_repeated_failures_end_the_discussion_with_error() -> None:
    def turn(agent: str, n: int, prompt: str) -> Any:
        return "basura" if agent == "ana" else {}

    record = make_record(config=DebateConfig(max_rounds=1))
    engine, _, sink = make_engine(ScriptedDebate(turn=turn), record)
    run_to_end(engine)
    ana_discussion = next(d for d in engine.record.discussions if "ana" in d.agents)
    assert ana_discussion.end_reason == "error"
    assert len(events_of(sink, "turn_failed")) == 2
    assert engine.record.status == "completed"


def test_a_transport_error_is_retried_once() -> None:
    state = {"failed": False}

    def turn(agent: str, n: int, prompt: str) -> Any:
        if agent == "ana" and n == 1 and not state["failed"]:
            state["failed"] = True
            return LLMError("caída puntual")
        return {}

    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=1))
    engine, _, sink = make_engine(ScriptedDebate(turn=turn), record)
    run_to_end(engine)
    assert not events_of(sink, "turn_failed") and len(engine.record.turns) == 4


def start_first_turns(engine: Any, how_many: int) -> None:
    for _ in range(how_many):
        engine.tick()


def test_more_on_a_running_discussion_adds_turns_per_agent() -> None:
    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=2))
    engine, _, sink = make_engine(record=record)
    start_first_turns(engine, 2)  # start + begin round + 1 turn
    assert engine.round_no == 1
    engine.grant_extra_turns("1", 2)
    run_to_end(engine)
    first = engine.record.discussions[0]
    assert first.turn_budget == {a: 4 for a in first.agents} and first.turns_done == {a: 4 for a in first.agents}
    second = engine.record.discussions[1]
    assert second.turns_done == {a: 2 for a in second.agents}
    assert events_of(sink, "extra_turns_granted")


def test_more_on_an_ended_discussion_of_the_current_round_reopens_it() -> None:
    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=1))
    engine, _, sink = make_engine(record=record)
    engine.tick()
    while not all(d.status == "ended" for d in engine.record.discussions):
        engine.tick()
    engine.grant_extra_turns("R1-P2", 1)
    assert engine.record.discussions[1].status == "running"
    assert events_of(sink, "discussion_reopened")
    run_to_end(engine)
    assert engine.record.discussions[1].turns_done == {a: 2 for a in engine.record.discussions[1].agents}


def test_more_is_refused_for_previous_rounds_and_unknown_pairs() -> None:
    record = make_record(config=DebateConfig(max_rounds=2, min_turns_per_agent=1))
    engine, _, _ = make_engine(record=record)
    while engine.round_no < 2:
        engine.tick()
    with pytest.raises(EngineCommandError):
        engine.grant_extra_turns("R1-P1", 1)
    with pytest.raises(EngineCommandError):
        engine.grant_extra_turns("9", 1)
    with pytest.raises(EngineCommandError):
        engine.grant_extra_turns("1", 0)


def test_the_opener_speaks_first_and_speakers_alternate() -> None:
    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=2))
    engine, _, _ = make_engine(record=record)
    run_to_end(engine)
    for discussion in engine.record.discussions:
        turns = [t for t in engine.record.turns if t.discussion_id == discussion.discussion_id]
        assert turns[0].agent == discussion.opener
        assert [t.agent for t in turns[:2]] == [discussion.opener, next(a for a in discussion.agents if a != discussion.opener)]
        assert [t.index_in_discussion for t in turns] == [1, 2, 3, 4]


def test_the_two_discussions_of_a_round_interleave() -> None:
    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=2))
    engine, _, _ = make_engine(record=record)
    run_to_end(engine)
    assert [t.discussion_id for t in engine.record.turns[:4]] == ["R1-P1", "R1-P2", "R1-P1", "R1-P2"]


def test_five_agents_one_waits_and_the_waiter_rotates() -> None:
    agents = {**DEFAULT_AGENTS, "eva": ("a favor", 55, 5, 5, 10)}
    record = make_record(agents, DebateConfig(max_rounds=4, min_turns_per_agent=1))
    engine, _, sink = make_engine(ScriptedDebate(agents), record)
    run_to_end(engine)
    waiters = [r.waiting for r in engine.record.rounds]
    assert all(waiters) and all(a != b for a, b in zip(waiters, waiters[1:], strict=False))
    assert all(len(r.pairs) == 2 for r in engine.record.rounds)
    waiting_events = [e.data["waiting"] for e in events_of(sink, "round_started")]
    assert waiting_events == waiters


def test_max_rounds_ends_with_an_automatic_vote() -> None:
    record = make_record(config=DebateConfig(max_rounds=2, min_turns_per_agent=1))
    engine, _, sink = make_engine(record=record)
    run_to_end(engine)
    assert len(engine.record.rounds) == 2 and len(engine.record.votes) == 4
    assert engine.record.outcome is not None and engine.record.outcome.label == "empate"
    types = [e.type.value for e in sink.history]
    assert types.index("round_ended") < types.index("vote_started") < types.index("outcome_decided")


def test_vote_command_ends_discussions_with_reason_vote() -> None:
    engine, _, sink = make_engine()
    start_first_turns(engine, 4)
    engine.request_vote()
    run_to_end(engine)
    assert {d.end_reason for d in engine.record.discussions} == {"vote"}
    assert len(engine.record.rounds) == 1 and len(engine.record.votes) == 4
    assert engine.record.status == "completed"


def test_close_ends_everything_with_cerrado_and_no_vote_calls() -> None:
    engine, runtime, _ = make_engine()
    start_first_turns(engine, 5)
    engine.request_close()
    run_to_end(engine)
    assert engine.record.status == "closed" and engine.record.outcome.label == "cerrado"
    assert not engine.record.votes
    assert not [p for _, p in runtime.calls if kind_of(p) == "vote"]
    assert {d.end_reason for d in engine.record.discussions} == {"close"}


def test_vote_labels_with_a_tie_a_failed_vote_and_no_quorum() -> None:
    votes = {
        "ana": {"choice": "a favor", "confidence": 90, "note": "x"},
        "beto": {"choice": "en contra", "confidence": 60, "note": "y"},
        "carla": LLMError("caído"),
        "dani": "esto no es un voto",
    }

    def vote_script(label: str, prompt: str, index: int) -> str:
        if kind_of(prompt) == "vote" and not isinstance(votes[label], dict):
            if isinstance(votes[label], BaseException):
                raise votes[label]
            return votes[label]
        return ScriptedDebate(votes={k: v for k, v in votes.items() if isinstance(v, dict)})(label, prompt, index)

    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=1))
    engine, _, sink = make_engine(vote_script, record)
    run_to_end(engine)
    outcome = engine.record.outcome
    assert outcome is not None and outcome.label == "empate"
    assert outcome.counts["sin respuesta"] == 2 and outcome.counts["abstencion"] == 0
    assert outcome.weighted["a favor"] == 90
    assert len(events_of(sink, "vote_failed")) == 2
    failed = [v for v in engine.record.votes if v.status == "failed"]
    assert len(failed) == 2 and all(v.choice is None for v in failed)


def test_a_vote_that_fails_twice_is_sin_respuesta_not_an_abstention() -> None:
    def vote_script(label: str, prompt: str, index: int) -> str:
        if kind_of(prompt) in ("vote", "corrective") and label == "ana" and "voto" in prompt.lower():
            raise LLMError("caído")
        return ScriptedDebate()(label, prompt, index)

    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=1))
    engine, _, _ = make_engine(vote_script, record)
    run_to_end(engine)
    ana_vote = next(v for v in engine.record.votes if v.agent == "ana")
    assert ana_vote.status == "failed" and ana_vote.choice is None
    assert engine.record.outcome.counts["sin respuesta"] == 1


def test_plenary_on_runs_one_turn_per_agent_before_the_vote_and_accumulates_messages() -> None:
    script = ScriptedDebate()
    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=1, plenary=True))
    engine, _, sink = make_engine(script, record)
    run_to_end(engine)
    plenary = [t for t in engine.record.turns if t.kind == "plenary"]
    assert len(plenary) == 4 and {t.agent for t in plenary} == set(DEFAULT_AGENTS)
    types = [e.type.value for e in sink.history]
    assert types.index("plenary_started") < types.index("plenary_ended") < types.index("vote_started")
    second_prompts = [script.prompts_of(a, "plenary") for a in DEFAULT_AGENTS]
    sizes = sorted(len(p[0].split("<<<INICIO MENSAJE>>>")) - 1 for p in second_prompts)
    assert sizes == [0, 1, 2, 3]  # each later speaker sees every earlier plenary message
    last = max(plenary, key=lambda t: t.index_in_discussion)
    assert last.discussion_id == "PL"


def test_plenary_off_by_default() -> None:
    engine, _, sink = make_engine(record=make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=1)))
    run_to_end(engine)
    assert not [t for t in engine.record.turns if t.kind == "plenary"]
    assert not events_of(sink, "plenary_started")


def test_a_session_that_cannot_start_fails_the_debate_and_saves_nothing_invented() -> None:
    def down(label: str, prompt: str, index: int) -> str:
        raise LLMError("sin servidor")

    engine, runtime, sink = make_engine(down)
    assert engine.tick() is False
    assert engine.record.status == "failed" and not engine.record.turns
    assert events_of(sink, "session_failed") and events_of(sink, "error")


def test_interrupt_keeps_everything_recorded() -> None:
    engine, _, sink = make_engine()
    start_first_turns(engine, 6)
    done = len(engine.record.turns)
    engine.interrupt(reason="Ctrl+C")
    assert engine.record.status == "interrupted" and len(engine.record.turns) == done
    assert engine.record.outcome is None and events_of(sink, "debate_interrupted")
    assert engine.tick() is False


def test_events_have_strictly_increasing_seq() -> None:
    engine, _, sink = make_engine(record=make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=1)))
    run_to_end(engine)
    seqs = [e.seq for e in sink.history]
    assert seqs == sorted(set(seqs)) and seqs[0] == 1
    assert json.loads(sink.history[0].model_dump_json())["type"] == "debate_started"
