"""Turn, answer and vote parsing."""

from __future__ import annotations

import json

import pytest

from src.engine.protocol import parse_answer, parse_turn, parse_vote


def turn(**kw: object) -> str:
    base = {"stance": "en contra", "confidence": 70, "argument": "Arg", "reaction": "R",
            "wants_to_end": False, "red_line": None}
    base.update(kw)
    return json.dumps(base)


def test_a_complete_turn_parses() -> None:
    payload = parse_turn(turn())
    assert payload is not None
    assert (payload.stance, payload.confidence, payload.argument, payload.reaction) == ("en contra", 70, "Arg", "R")
    assert payload.wants_to_end is False and payload.red_line is None and payload.warnings == []


@pytest.mark.parametrize("raw", ["", "nada de json", "[1, 2]", turn(argument=""), turn(argument=None), "{}"])
def test_invalid_payloads_are_rejected(raw: str) -> None:
    assert parse_turn(raw) is None


def test_json_inside_prose_and_fences_is_found() -> None:
    assert parse_turn("Claro:\n```json\n" + turn() + "\n```") is not None


def test_an_unknown_stance_is_a_warning_not_an_abstention() -> None:
    payload = parse_turn(turn(stance="quizá"))
    assert payload is not None and payload.stance is None and payload.warnings


def test_a_missing_confidence_is_a_warning() -> None:
    payload = parse_turn(turn(confidence="alta"))
    assert payload is not None and payload.confidence is None and payload.warnings


@pytest.mark.parametrize("value", ["true", "si", 1, "yes"])
def test_wants_to_end_only_accepts_json_booleans(value: object) -> None:
    payload = parse_turn(turn(wants_to_end=value))
    assert payload is not None and payload.wants_to_end is False
    assert any("wants_to_end" in w for w in payload.warnings)


def test_wants_to_end_true_is_read() -> None:
    payload = parse_turn(turn(wants_to_end=True))
    assert payload is not None and payload.wants_to_end is True


def test_red_line_claims() -> None:
    good = parse_turn(turn(red_line={"index": 2, "explanation": "cedí"}))
    assert good is not None and good.red_line is not None
    assert (good.red_line.index, good.red_line.explanation) == (2, "cedí")
    bad = parse_turn(turn(red_line={"index": "dos"}))
    assert bad is not None and bad.red_line is not None and bad.red_line.index == 0


def test_answers() -> None:
    assert parse_answer('{"answer": " Sí "}') == "Sí"
    assert parse_answer("sin json") is None
    assert parse_answer('{"answer": ""}') is None


def test_votes() -> None:
    vote = parse_vote('{"choice": "A favor", "confidence": 80, "note": "ok"}')
    assert vote is not None and (vote.choice, vote.confidence, vote.note) == ("a favor", 80, "ok")
    assert parse_vote('{"choice": "talvez"}') is None
    assert parse_vote("nada") is None
    no_conf = parse_vote('{"choice": "en contra"}')
    assert no_conf is not None and no_conf.confidence is None
