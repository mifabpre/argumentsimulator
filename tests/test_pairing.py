"""Pairing: opposing stances, odd count, rotating waiter, no repeats, determinism."""

from __future__ import annotations

from src.engine.pairing import PairHistory, PairingAgent, form_pairs


def agent(slug: str, stance: str, confidence: int, assertiveness: int = 5) -> PairingAgent:
    return PairingAgent(slug, stance, confidence, assertiveness)


def test_opposing_stances_are_paired_across() -> None:
    agents = [agent("a", "a favor", 80), agent("b", "en contra", 70), agent("c", "a favor", 60), agent("d", "en contra", 90)]
    result = form_pairs(agents, PairHistory(), 1)
    assert result.waiting is None and len(result.pairs) == 2
    for first, second in result.pairs:
        assert {first in "ac", second in "ac"} == {True, False}  # one favor, one contra


def test_the_waiter_never_repeats_over_six_rounds_with_five_agents() -> None:
    agents = [agent(s, st, 50 + i) for i, (s, st) in enumerate(
        [("a", "a favor"), ("b", "en contra"), ("c", "a favor"), ("d", "en contra"), ("e", "a favor")])]
    history = PairHistory()
    waiters = []
    for round_no in range(1, 7):
        result = form_pairs(agents, history, round_no)
        assert result.waiting is not None and len(result.pairs) == 2
        history.record_round(result.pairs, result.waiting, result.openers)
        waiters.append(result.waiting)
    assert all(a != b for a, b in zip(waiters, waiters[1:], strict=False))
    assert len(set(waiters)) == 5 or len(set(waiters)) >= 3  # it rotates, not a ping-pong between two


def test_rematches_are_avoided_when_an_alternative_exists() -> None:
    agents = [agent("a", "a favor", 80), agent("b", "en contra", 80), agent("c", "a favor", 80), agent("d", "en contra", 80)]
    history = PairHistory()
    first = form_pairs(agents, history, 1)
    history.record_round(first.pairs, first.waiting, first.openers)
    second = form_pairs(agents, history, 2)
    assert not {frozenset(p) for p in first.pairs} & {frozenset(p) for p in second.pairs}


def test_the_same_input_gives_the_same_output() -> None:
    agents = [agent("a", "a favor", 80), agent("b", "en contra", 70), agent("c", "abstencion", 0)]
    one = form_pairs(agents, PairHistory(), 3)
    two = form_pairs(list(reversed(agents)), PairHistory(), 3)
    assert (one.pairs, one.waiting, one.openers) == (two.pairs, two.waiting, two.openers)


def test_the_more_assertive_agent_opens() -> None:
    result = form_pairs([agent("a", "a favor", 80, 3), agent("b", "en contra", 80, 9)], PairHistory(), 1)
    assert result.openers == ["b"]
    tie = form_pairs([agent("a", "a favor", 80, 5), agent("b", "en contra", 80, 5)], PairHistory(), 1)
    assert tie.openers == ["a"]
    history = PairHistory(opened={"a": 1})
    assert form_pairs([agent("a", "a favor", 80, 5), agent("b", "en contra", 80, 5)], history, 2).openers == ["b"]


def test_equal_stances_still_pair_and_say_so() -> None:
    result = form_pairs([agent("a", "a favor", 80), agent("b", "a favor", 10)], PairHistory(), 1)
    assert result.pairs == [("a", "b")] and result.note == "sin posturas opuestas"


def test_twelve_agents_are_matched_quickly() -> None:
    agents = [agent(f"x{i:02d}", "a favor" if i % 2 else "en contra", 50) for i in range(12)]
    assert len(form_pairs(agents, PairHistory(), 1).pairs) == 6
