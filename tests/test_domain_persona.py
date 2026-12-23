"""check_persona: parameters are reported, never silently substituted."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from src.domain.persona import ArgumentStyle, Persona, check_persona, persona_hash

PARAMS = ("persuasibility", "assertiveness", "verbosity", "emotionality", "argument_style")


@pytest.mark.parametrize("slug", ["alvaro", "elena-marchetti", "marcus-vale", "pepe"])
def test_each_real_persona_loads_reviewed_with_its_values_intact(
    slug: str, fixtures_dir: Path
) -> None:
    raw = json.loads((fixtures_dir / "cast" / f"{slug}.json").read_text(encoding="utf-8"))
    check = check_persona(raw)

    assert check.issues == [] and check.defaulted_fields == []
    assert check.persona.params_reviewed is True
    dumped = check.persona.model_dump(mode="json")
    for name in PARAMS:
        assert dumped[name] == raw[name]


def test_a_persona_without_the_parameters_gets_defaults_and_is_not_reviewed(
    fixtures_dir: Path,
) -> None:
    raw = json.loads((fixtures_dir / "persona_no_params.json").read_text(encoding="utf-8"))
    check = check_persona(raw)

    persona = check.persona
    assert (persona.assertiveness, persona.verbosity, persona.emotionality) == (5, 5, 5)
    assert persona.argument_style == ArgumentStyle.LOGICAL
    assert persona.persuasibility == 6  # present in the file, kept
    assert check.defaulted_fields == ["assertiveness", "verbosity", "emotionality", "argument_style"]
    assert check.issues == [] and persona.params_reviewed is False


@pytest.mark.parametrize(
    ("field", "raw_value", "applied"),
    [
        ("persuasibility", 99, 10),
        ("verbosity", -1, 0),
        ("assertiveness", "alto", 5),
        ("emotionality", True, 5),
        ("persuasibility", 7.6, 8),
        ("argument_style", "poetic", "logical"),
        ("argument_style", 3, "logical"),
    ],
)
def test_an_invalid_parameter_is_reported_not_silently_changed(
    persona_payload: Any, field: str, raw_value: Any, applied: Any
) -> None:
    check = check_persona(persona_payload(**{field: raw_value}))

    [issue] = check.issues
    assert issue.field == field and issue.raw_value == raw_value
    assert issue.applied_value == applied
    assert issue.severity == "warning" and issue.message_es
    assert check.persona.params_reviewed is False
    assert check.raw[field] == raw_value  # the source value stays visible to the UI


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [("7", 7), (7.0, 7), ("lógico", "logical"), ("De Autoridad", "authority"), ("ético", "ethical")],
)
def test_harmless_spellings_are_accepted_without_issues(
    persona_payload: Any, raw_value: Any, expected: Any
) -> None:
    field = "persuasibility" if isinstance(expected, int) else "argument_style"
    payload = persona_payload(**{field: raw_value})
    payload.update({n: 5 for n in PARAMS[:-1] if n != field})
    payload.setdefault("argument_style", "logical")
    check = check_persona(payload)

    assert check.issues == []
    assert check.persona.model_dump(mode="json")[field] == expected


def test_params_reviewed_false_in_the_file_stays_false(persona_payload: Any) -> None:
    payload = persona_payload(
        persuasibility=4, assertiveness=4, verbosity=4, emotionality=4,
        argument_style="ethical", params_reviewed=False,
    )
    check = check_persona(payload)

    assert check.issues == [] and check.persona.params_reviewed is False


def test_checking_does_not_touch_its_input(persona_payload: Any) -> None:
    payload = persona_payload(persuasibility=99)
    snapshot = json.dumps(payload, sort_keys=True)
    check_persona(payload)
    assert json.dumps(payload, sort_keys=True) == snapshot


def test_unknown_fields_survive_in_the_persona(persona_payload: Any) -> None:
    check = check_persona(persona_payload(campo_futuro={"x": 1}))
    assert check.persona.model_dump(mode="json")["campo_futuro"] == {"x": 1}


def test_the_bare_model_rejects_what_the_check_reports(persona_payload: Any) -> None:
    with pytest.raises(ValueError):
        Persona.model_validate(persona_payload(persuasibility=99))
    with pytest.raises(ValueError):
        Persona.model_validate(persona_payload(argument_style="poetic"))


def test_the_hash_ignores_bookkeeping_but_not_the_character(persona_payload: Any) -> None:
    base = check_persona(persona_payload()).persona
    same = base.model_copy(update={"params_reviewed": True, "updated_at": "2026-01-01"})
    changed = base.model_copy(update={"assertiveness": 9})
    assert persona_hash(base) == persona_hash(same)
    assert persona_hash(base) != persona_hash(changed)


def test_a_real_file_is_never_rewritten_by_checking_it(tmp_path: Path, fixtures_dir: Path) -> None:
    target = tmp_path / "alvaro.json"
    shutil.copy(fixtures_dir / "cast" / "alvaro.json", target)
    before = target.read_bytes()
    check_persona(json.loads(target.read_text(encoding="utf-8")))
    assert target.read_bytes() == before
