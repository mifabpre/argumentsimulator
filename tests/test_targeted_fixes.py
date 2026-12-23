"""Regression tests for the targeted fixes after Phase 3."""

from __future__ import annotations

from collections import Counter

from src.domain.debate import DebateConfig
from src.engine.engine import DebateEngine, EventSink
from src.llm.fake import FakeRuntime, demo_runtime
from tests.engine_helpers import make_engine, make_record, run_to_end


def test_demo_script_gives_every_discussion_the_minimum_turns():
    record = make_record(config=DebateConfig(max_rounds=3))
    runtime = demo_runtime()
    sink = EventSink(None, record.situation_slug, record.debate_id)
    engine = DebateEngine(record, runtime, sink, retry_delay_s=0.0, sleep=lambda _s: None)
    run_to_end(engine)
    assert len(record.discussions) >= 6
    for discussion in record.discussions:
        counts = Counter(t.agent for t in record.turns if t.discussion_id == discussion.discussion_id)
        assert all(counts[slug] >= 5 for slug in discussion.agents), (discussion.discussion_id, counts)


# ---------------------------------------------------------------- fix 2: pairing

from src.engine.pairing import PairHistory, PairingAgent, form_pairs  # noqa: E402


def _five() -> list[PairingAgent]:
    return [
        PairingAgent("a1", "a favor", 80),
        PairingAgent("a2", "a favor", 70),
        PairingAgent("c1", "en contra", 80),
        PairingAgent("c2", "en contra", 70),
        PairingAgent("c3", "en contra", 60),
    ]


def test_waiter_is_chosen_with_the_matching_so_pairs_stay_opposed():
    agents = _five()
    stance = {a.slug: a.stance for a in agents}
    history = PairHistory()
    for round_no in (1, 2):
        result = form_pairs(agents, history, round_no)
        history.record_round(result.pairs, result.waiting, result.openers)
        assert all(stance[a] != stance[b] for a, b in result.pairs), (round_no, result)


def test_waiter_rotation_never_repeats_over_six_rounds():
    agents = _five()
    history = PairHistory()
    waiters = []
    for round_no in range(1, 7):
        result = form_pairs(agents, history, round_no)
        history.record_round(result.pairs, result.waiting, result.openers)
        waiters.append(result.waiting)
    assert all(a != b for a, b in zip(waiters, waiters[1:], strict=False)), waiters


# ---------------------------------------------------------------- fix 4: all partner turns

import threading  # noqa: E402

from tests.engine_helpers import ScriptedDebate  # noqa: E402

TWO = {"ana": ("a favor", 80, 5, 5, 10), "beto": ("en contra", 70, 5, 5, 10)}


def test_every_partner_turn_since_the_agent_last_spoke_is_delivered():
    script = ScriptedDebate(TWO)
    engine, _, _ = make_engine(script, make_record(TWO, DebateConfig(max_rounds=1, min_turns_per_agent=1)))
    while not engine.record.discussions:
        engine.tick()
    discussion = engine.record.discussions[0]
    discussion.turn_budget = {"ana": 3, "beto": 1}  # ana will speak twice in a row
    while discussion.status != "ended":
        engine.tick()
    engine.grant_extra_turns("1", 1)
    while discussion.turns_done["beto"] < 2:
        engine.tick()
    prompt = script.prompts_of("beto", "turn")[-1]
    assert "ARG-ana-2" in prompt and "ARG-ana-3" in prompt
    assert "ARG-ana-1" not in prompt  # already delivered with beto's first turn


# ---------------------------------------------------------------- fix 5: interrupted reason


def test_interrupt_ends_open_discussions_with_the_interrupted_reason():
    engine, _, sink = make_engine(record=make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=3)))
    for _ in range(4):
        engine.tick()
    assert any(d.status == "running" for d in engine.record.discussions)
    engine.interrupt(reason="Ctrl+C")
    ended = [d for d in engine.record.discussions if d.end_reason == "interrupted"]
    assert ended and not any(d.end_reason == "close" for d in engine.record.discussions)
    from src.engine.replay import END_REASON_ES

    assert "interrupted" in END_REASON_ES


# ---------------------------------------------------------------- fix 6: thread-safe snapshot


def test_snapshot_waits_for_a_mutation_in_progress():
    engine, _, _ = make_engine()
    engine.tick()
    done = threading.Event()

    def reader() -> None:
        engine.snapshot()
        done.set()

    with engine._state_lock:
        thread = threading.Thread(target=reader)
        thread.start()
        assert not done.wait(0.2)  # blocked while the worker is mutating state
    assert done.wait(5)
    thread.join()


def test_snapshot_is_not_blocked_while_an_llm_call_is_in_flight():
    gate = threading.Event()
    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=1))
    script = ScriptedDebate()
    runtime = FakeRuntime(script, latency=gate)
    sink = EventSink(None, record.situation_slug, record.debate_id)
    engine = DebateEngine(record, runtime, sink, retry_delay_s=0.0, sleep=lambda _s: None)
    worker = threading.Thread(target=engine.tick, daemon=True)
    worker.start()
    assert runtime.call_started.wait(5)
    result: list[dict] = []
    reader = threading.Thread(target=lambda: result.append(engine.snapshot()), daemon=True)
    reader.start()
    reader.join(2)
    gate.set()
    worker.join(5)
    assert result, "snapshot blocked behind the in-flight LLM call"
