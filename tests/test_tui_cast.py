"""Elenco screen: generate, create from a description, edit, review, pick existing."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from src.llm.fake import FakeRuntime
from src.services import situations as situation_service
from src.ui.tui.cast_screen import cast_screen
from tests.tui_helpers import make_ctx, screen_text

LUCIA = {
    "slug": "lucia", "name": "Lucía", "archetype": "jurista", "values": ["orden"],
    "speaking_style": "pausado", "red_lines": ["no mentir"], "background": "x",
    "persuasibility": 4, "assertiveness": 6, "verbosity": 3, "emotionality": 2,
    "argument_style": "authority",
}


def saved(data_root: Path, slug: str) -> dict[str, Any]:
    return json.loads((data_root / "cast" / f"{slug}.json").read_text(encoding="utf-8"))


def test_create_from_a_description_reviews_every_value_then_saves(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    runtime = FakeRuntime({"one_shot": [json.dumps({**LUCIA, "description": "x"})]})
    ctx, reader = make_ctx(["c", "Una jurista pausada", ".fin", "s", "ok", "b"], runtime=runtime)
    cast_screen(ctx, "s")
    text = screen_text(ctx)
    assert "Guardado: Lucía." in text  # saved as soon as the AI proposed it, with no question
    assert not any("¿Guardar" in prompt for prompt in reader.prompts)
    assert "Se deja convencer: normal (4)" in text and "Cómo convence: citando a quien sabe" in text  # every field is shown for review
    assert "persuasibility" not in text and "lucia" not in text.replace("Lucía", "")
    assert saved(data_root, "lucia")["params_reviewed"] is True
    assert "lucia" in situation_service.get("s").agents
    assert runtime.closed and len(runtime.calls) == 1


def test_an_invalid_proposed_value_is_flagged_blocks_saving_and_is_fixed_by_hand(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    runtime = FakeRuntime({"one_shot": [json.dumps({**LUCIA, "persuasibility": 15})]})
    ctx, _ = make_ctx(["c", "Descripción", ".fin", "n", "ok", "persuasibility", "7", "ok", "b"], runtime=runtime)
    cast_screen(ctx, "s")
    text = screen_text(ctx)
    assert "fuera del rango" in text
    assert saved(data_root, "lucia")["persuasibility"] == 7


def test_cancelling_the_review_keeps_the_new_character_unreviewed(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    runtime = FakeRuntime({"one_shot": [json.dumps(LUCIA)]})
    ctx, _ = make_ctx(["c", "Descripción", ".fin", "n", "q", "b"], runtime=runtime)
    cast_screen(ctx, "s")
    assert saved(data_root, "lucia")["params_reviewed"] is False  # saved on creation, still to be looked at
    assert "Lucía sigue guardado, pero falta que lo mires." in screen_text(ctx)


def test_ctrl_c_during_the_review_keeps_the_new_character_unreviewed(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    runtime = FakeRuntime({"one_shot": [json.dumps(LUCIA)]})
    ctx, _ = make_ctx(["c", "Descripción", ".fin", "n", KeyboardInterrupt, "b"], runtime=runtime)
    cast_screen(ctx, "s")
    assert saved(data_root, "lucia")["params_reviewed"] is False


def test_a_failed_proposal_is_a_clean_error(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    runtime = FakeRuntime({"one_shot": ["no es json"]})
    ctx, _ = make_ctx(["c", "Descripción", ".fin", "b"], runtime=runtime)
    cast_screen(ctx, "s")
    assert "Error:" in screen_text(ctx) and "JSON" in screen_text(ctx)


def test_editing_an_existing_persona_confirms_before_overwriting(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    before = (data_root / "cast" / "alvaro.json").read_bytes()
    # edit -> alvaro -> change archetype -> ok -> "no" to the overwrite -> cancel the review
    ctx, reader = make_ctx(["e", "alvaro", "archetype", "otro", "ok", "n", "q", "b"])
    cast_screen(ctx, "s")
    assert any("Reemplaza lo que tenías guardado" in prompt for prompt in reader.prompts)
    assert (data_root / "cast" / "alvaro.json").read_bytes() == before

    ctx, _ = make_ctx(["e", "alvaro", "archetype", "otro", "ok", "s", "b"])
    cast_screen(ctx, "s")
    assert saved(data_root, "alvaro")["archetype"] == "otro"
    assert saved(data_root, "alvaro")["assertiveness"] == json.loads(before)["assertiveness"]  # params kept


def test_generate_saves_unreviewed_personas_and_offers_to_add_them(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    generated = [{**LUCIA, "slug": "uno", "name": "Uno"}, {**LUCIA, "slug": "dos", "name": "Dos"}]
    runtime = FakeRuntime({"one_shot": [json.dumps(generated)]})
    # Enter to start looking at them, then leave each review without saving
    ctx, _ = make_ctx(["g", "2", "s", "", "q", "s", "q", "b"], runtime=runtime)
    cast_screen(ctx, "s")
    assert saved(data_root, "uno")["params_reviewed"] is False
    assert {"uno", "dos"} <= set(situation_service.get("s").agents)
    text = screen_text(ctx)
    assert "La IA va a inventar 2 personajes. No cierres la ventana." in text and "creando personajes" in text
    assert "Listo. Mira cada personaje y confirma que te gusta. Pulsa Enter para empezar." in text
    assert "Revisa a Uno" in text and "Revisa a Dos" in text


def test_generate_then_reviewing_each_character_marks_it_reviewed(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    generated = [{**LUCIA, "slug": "uno", "name": "Uno"}]
    runtime = FakeRuntime({"one_shot": [json.dumps(generated)]})
    ctx, _ = make_ctx(["g", "1", "s", "", "ok", "s", "b"], runtime=runtime)
    cast_screen(ctx, "s")
    assert saved(data_root, "uno")["params_reviewed"] is True


def test_review_pending_lists_only_unreviewed_personas(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    path = data_root / "cast" / "pepe.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["params_reviewed"] = False
    path.write_text(json.dumps(payload), encoding="utf-8")
    ctx, _ = make_ctx(["v", "pepe", "ok", "s", "b"])
    cast_screen(ctx, "s")
    assert saved(data_root, "pepe")["params_reviewed"] is True
    ctx, _ = make_ctx(["v", "b"])
    cast_screen(ctx, "s")
    assert "No hay personajes que mirar" in screen_text(ctx)


def test_pick_existing_personas_for_the_situation(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    ctx, _ = make_ctx(["s", "marcus-vale", "b"])
    cast_screen(ctx, "s")
    assert "marcus-vale" in situation_service.get("s").agents


def test_the_status_table_flags_a_missing_persona(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    (data_root / "cast" / "pepe.json").unlink()
    ctx, _ = make_ctx(["b"])
    cast_screen(ctx, "s")
    assert "Falta crear este personaje." in screen_text(ctx)


@pytest.mark.parametrize("field", ["persuasibility", "verbosity"])
def test_a_non_numeric_value_is_reported_not_silently_replaced(
    field: str, data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    before = (data_root / "cast" / "alvaro.json").read_bytes()
    ctx, _ = make_ctx(["e", "alvaro", field, "abc", "ok", "q", "b"])
    cast_screen(ctx, "s")
    assert (data_root / "cast" / "alvaro.json").read_bytes() == before
    assert "abc" in screen_text(ctx)
