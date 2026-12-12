"""services.cast: generate, propose, save_reviewed, edit_field, listing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.errors import Conflict, InvalidInput, LLMError
from src.llm.fake import FakeRuntime
from src.services import cast as cast_service
from src.services import situations as situation_service

FULL = {
    "slug": "lucia", "name": "Lucía", "archetype": "jurista", "values": ["orden"],
    "speaking_style": "pausado", "red_lines": ["no mentir"], "background": "x",
    "persuasibility": 4, "assertiveness": 6, "verbosity": 3, "emotionality": 2,
    "argument_style": "authority",
}


def proposal(**overrides: Any) -> str:
    return json.dumps({**FULL, "description": "una jurista", **overrides})


def test_propose_returns_a_complete_draft_and_saves_nothing(data_root: Path) -> None:
    runtime = FakeRuntime({"one_shot": [proposal()]})
    check = cast_service.propose_from_description("Una jurista pausada", runtime)

    assert check.issues == [] and check.persona.slug == "lucia"
    assert check.persona.argument_style.value == "authority" and not check.persona.params_reviewed
    assert not list((data_root / "cast").iterdir())
    assert "Una jurista pausada" in runtime.calls[0][1]


def test_propose_reports_an_out_of_range_value_instead_of_clamping(data_root: Path) -> None:
    runtime = FakeRuntime({"one_shot": [proposal(persuasibility=15)]})
    check = cast_service.propose_from_description("x", runtime)

    [issue] = check.issues
    assert issue.field == "persuasibility" and issue.raw_value == 15
    assert check.raw["persuasibility"] == 15


def test_propose_keeps_the_user_description_and_makes_the_slug_unique(real_cast: Path) -> None:
    runtime = FakeRuntime({"one_shot": [proposal(slug="alvaro", description="")]})
    check = cast_service.propose_from_description("Mi descripción", runtime)
    assert check.persona.slug == "alvaro-2" and check.persona.description == "Mi descripción"


def test_propose_failures_are_clear(data_root: Path) -> None:
    with pytest.raises(LLMError, match="JSON"):
        cast_service.propose_from_description("x", FakeRuntime({"one_shot": ["no json"]}))
    with pytest.raises(InvalidInput):
        cast_service.propose_from_description("  ", FakeRuntime())


def test_generate_saves_unreviewed_personas_and_never_overwrites(real_cast: Path) -> None:
    items = [{**FULL, "slug": "alvaro"}, {**FULL, "slug": "nuevo", "persuasibility": 99}]
    before = (real_cast / "alvaro.json").read_bytes()
    checks = cast_service.generate(2, FakeRuntime({"one_shot": [json.dumps(items)]}))

    assert [c.persona.slug for c in checks] == ["alvaro-2", "nuevo"]
    assert (real_cast / "alvaro.json").read_bytes() == before
    saved = json.loads((real_cast / "nuevo.json").read_text(encoding="utf-8"))
    assert saved["params_reviewed"] is False and saved["persuasibility"] == 10
    assert [i.field for i in checks[1].issues] == ["persuasibility"]


def test_generate_validates_count_and_reply(data_root: Path) -> None:
    with pytest.raises(InvalidInput):
        cast_service.generate(0, FakeRuntime())
    with pytest.raises(LLMError):
        cast_service.generate(2, FakeRuntime({"one_shot": ["nada"]}))


def test_save_reviewed_writes_a_reviewed_file_and_keeps_extras(data_root: Path) -> None:
    persona = cast_service.save_reviewed({**FULL, "campo_futuro": {"x": 1}})
    saved = json.loads((data_root / "cast" / "lucia.json").read_text(encoding="utf-8"))
    assert persona.params_reviewed and saved["params_reviewed"] is True
    assert saved["campo_futuro"] == {"x": 1} and saved["updated_at"]
    with pytest.raises(Conflict):
        cast_service.save_reviewed(FULL)
    cast_service.save_reviewed({**FULL, "name": "Otra"}, overwrite=True)


@pytest.mark.parametrize(
    "patch",
    [{"persuasibility": 99}, {"verbosity": -1}, {"assertiveness": "alto"}, {"argument_style": "poetic"}],
)
def test_save_reviewed_refuses_any_issue(data_root: Path, patch: dict[str, Any]) -> None:
    with pytest.raises(InvalidInput) as error:
        cast_service.save_reviewed({**FULL, **patch})
    assert error.value.message_es.startswith("No se puede guardar el personaje")
    assert not list((data_root / "cast").iterdir())


def test_save_reviewed_refuses_missing_parameters(data_root: Path) -> None:
    draft = {k: v for k, v in FULL.items() if k != "verbosity"}
    with pytest.raises(InvalidInput, match="verbosity"):
        cast_service.save_reviewed(draft)


def test_edit_field_keeps_invalid_text_so_the_check_can_report_it() -> None:
    draft = cast_service.edit_field(dict(FULL), "persuasibility", "abc")
    assert draft["persuasibility"] == "abc" and FULL["persuasibility"] == 4
    assert cast_service.edit_field(draft, "persuasibility", "7")["persuasibility"] == 7
    assert cast_service.edit_field(draft, "values", "a; b\nc")["values"] == ["a", "b", "c"]
    with pytest.raises(InvalidInput):
        cast_service.edit_field(draft, "slug", "otro")
    with pytest.raises(InvalidInput):
        cast_service.edit_field(draft, "nada", "x")


def test_list_personas_flags_review_state_and_usage(real_cast: Path, data_root: Path) -> None:
    (data_root / "cast" / "lucia.json").write_text(json.dumps({**FULL, "params_reviewed": False}), encoding="utf-8")
    situation_service.create("s", ["alvaro", "lucia"])
    listings, warnings = cast_service.list_personas()
    by_slug = {item.persona.slug: item for item in listings}
    assert warnings == [] and by_slug["alvaro"].reviewed and not by_slug["lucia"].reviewed
    assert by_slug["alvaro"].used_by == ["s"] and by_slug["pepe"].used_by == []
