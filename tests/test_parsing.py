"""One JSON extractor for every model reply."""

from __future__ import annotations

import pytest

from src.llm.parsing import extract_json_array, extract_json_object


def test_extracts_a_bare_object() -> None:
    assert extract_json_object('{"a": 1}') == {"a": 1}


def test_extracts_an_object_from_a_code_fence() -> None:
    assert extract_json_object('```json\n{"a": 1}\n```') == {"a": 1}


def test_extracts_an_object_surrounded_by_prose() -> None:
    assert extract_json_object('Claro, aquí va: {"a": {"b": 2}} Espero que sirva.') == {"a": {"b": 2}}


def test_picks_the_first_valid_object_when_braces_appear_in_prose() -> None:
    assert extract_json_object('Nota {sin cerrar. Luego {"ok": true} fin }') == {"ok": True}


def test_object_extractor_ignores_arrays() -> None:
    assert extract_json_object("[1, 2, 3]") is None


@pytest.mark.parametrize("raw", ["", "   ", "sin json", "{roto", None])
def test_object_extractor_returns_none_for_garbage(raw: str | None) -> None:
    assert extract_json_object(raw) is None  # type: ignore[arg-type]


def test_extracts_an_array() -> None:
    assert extract_json_array('Aquí: [{"slug": "a"}, {"slug": "b"}] listo') == [
        {"slug": "a"},
        {"slug": "b"},
    ]


def test_extracts_an_array_from_a_fence() -> None:
    assert extract_json_array('```\n[1, 2]\n```') == [1, 2]


def test_array_extractor_returns_none_for_an_object_or_garbage() -> None:
    assert extract_json_array('{"a": 1}') is None
    assert extract_json_array("nada") is None
