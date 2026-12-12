"""Persuasibility cap and verbosity limit."""

from __future__ import annotations

import pytest

from src.engine.enforcement import (
    TRUNCATION_MARK,
    apply_persuasibility,
    enforce_verbosity,
    max_argument_chars,
    max_confidence_delta,
)


@pytest.mark.parametrize(("p", "cap"), [(0, 4), (5, 24), (10, 44), (2, 12)])
def test_the_confidence_cap_formula(p: int, cap: int) -> None:
    assert max_confidence_delta(p) == cap


@pytest.mark.parametrize(("v", "chars"), [(0, 300), (5, 900), (10, 1500)])
def test_the_length_formula(v: int, chars: int) -> None:
    assert max_argument_chars(v) == chars


def test_a_stubborn_agent_cannot_flip_at_once() -> None:
    assert apply_persuasibility("en contra", 80, "a favor", 90, 2) == ("en contra", 68, True)


def test_an_open_agent_can_flip() -> None:
    assert apply_persuasibility("en contra", 20, "a favor", 20, 10) == ("a favor", 20, False)


def test_a_move_inside_the_cap_is_untouched() -> None:
    assert apply_persuasibility("a favor", 60, "a favor", 70, 5) == ("a favor", 70, False)


def test_moving_to_an_abstention_keeps_the_stated_confidence() -> None:
    assert apply_persuasibility("a favor", 20, "abstencion", 55, 10) == ("abstencion", 55, False)


def test_a_capped_walk_toward_zero_ends_on_an_abstention_only_when_reached() -> None:
    stance, confidence, capped = apply_persuasibility("en contra", 50, "abstencion", 50, 0)
    assert (stance, confidence, capped) == ("en contra", 46, True)


def test_short_text_is_not_touched() -> None:
    assert enforce_verbosity("Hola.", 300) == ("Hola.", False)


def test_long_text_is_cut_at_a_sentence_end_with_a_mark() -> None:
    text = "Primera frase. " + "Segunda frase muy larga " * 30
    out, truncated = enforce_verbosity(text, 100)
    assert truncated and out.endswith(TRUNCATION_MARK) and len(out) <= 100
    assert out.startswith("Primera frase.")


def test_without_a_sentence_end_it_cuts_at_a_space() -> None:
    out, truncated = enforce_verbosity("palabra " * 100, 50)
    assert truncated and len(out) <= 50 and out.endswith(TRUNCATION_MARK)
    assert out.removesuffix(TRUNCATION_MARK).split(" ")[-1] == "palabra"  # no half word
