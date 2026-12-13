"""Relations screen (Briefing step, option l): add, edit, remove, propose, run confirmation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.llm.fake import FakeRuntime, demo_runtime
from src.services import briefing as briefing_service
from src.services import relations as rel
from src.ui.tui.briefing_review import briefing_screen
from src.ui.tui.relations_screen import relations_screen
from tests.tui_helpers import make_ctx, screen_text


def build_run() -> None:
    reply = json.dumps({"opinion": "Opinión.", "initial_stance": "a favor", "initial_confidence": 60})
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [reply, reply]}))


def test_the_briefing_menu_offers_relations_and_opens_the_screen(make_v2: Any) -> None:
    make_v2("s")
    ctx, _ = make_ctx(["m", "l", "b", "b"])
    briefing_screen(ctx, "s")
    text = screen_text(ctx)
    assert "3) Cómo se llevan entre ellos (opcional)" in text
    assert "Todavía no pusiste cómo se llevan los personajes" in text


def test_add_with_the_inverse_for_a_symmetric_kind(make_v2: Any) -> None:
    make_v2("s")
    # a -> alvaro -> pepe -> rival -> no note -> inverse yes -> back
    ctx, _ = make_ctx(["a", "alvaro", "pepe", "rival", "", "s", "b"])
    relations_screen(ctx, "s")
    stored = rel.get_relations("s")
    forward, inverse = stored.between("alvaro", "pepe"), stored.between("pepe", "alvaro")
    assert forward is not None and inverse is not None
    assert forward.kind.value == "rival" and inverse.kind.value == "rival" and forward.origin == "user"
    assert "Guardado también al revés." in screen_text(ctx)


def test_a_directed_kind_does_not_offer_the_inverse(make_v2: Any) -> None:
    make_v2("s")
    ctx, reader = make_ctx(["a", "alvaro", "pepe", "distrusts", "se rió de mí", "b"])
    relations_screen(ctx, "s")
    assert rel.get_relations("s").between("pepe", "alvaro") is None
    assert not any("inversa" in prompt for prompt in reader.prompts)
    held = rel.get_relations("s").between("alvaro", "pepe")
    assert held is not None and held.note == "se rió de mí"
    assert "desconfía de" in screen_text(ctx)


def test_a_note_over_the_limit_is_asked_again(make_v2: Any) -> None:
    make_v2("s")
    ctx, _ = make_ctx(["a", "alvaro", "pepe", "trusts", "x" * 301, "corta", "b"])
    relations_screen(ctx, "s")
    held = rel.get_relations("s").between("alvaro", "pepe")
    assert held is not None and held.note == "corta"
    assert "el máximo es 300" in screen_text(ctx)


def test_edit_keeps_the_note_with_enter_and_changes_the_kind(make_v2: Any) -> None:
    make_v2("s")
    rel.set_relation("s", "alvaro", "pepe", "trusts", "nota vieja")
    ctx, _ = make_ctx(["e", "alvaro>pepe", "boss_of", "", "b"])
    relations_screen(ctx, "s")
    held = rel.get_relations("s").between("alvaro", "pepe")
    assert held is not None and held.kind.value == "boss_of" and held.note == "nota vieja"


def test_remove_asks_for_confirmation(make_v2: Any) -> None:
    make_v2("s")
    rel.set_relation("s", "alvaro", "pepe", "trusts")
    ctx, _ = make_ctx(["x", "alvaro>pepe", "n", "x", "alvaro>pepe", "s", "b"])
    relations_screen(ctx, "s")
    assert rel.get_relations("s").relations == []
    assert "Quitada." in screen_text(ctx)


def test_with_a_run_the_first_edit_asks_to_continue_and_no_changes_nothing(
    make_v2: Any, data_root: Path
) -> None:
    make_v2("s")
    build_run()
    ctx, reader = make_ctx(["a", "alvaro", "pepe", "trusts", "", "n", "b"])
    relations_screen(ctx, "s")
    assert any("tendrás que empezar de nuevo la Preparación" in prompt for prompt in reader.prompts)
    assert rel.get_relations("s").relations == []

    # Yes: saved, and it asks only once per visit.
    ctx, reader = make_ctx(["a", "alvaro", "pepe", "trusts", "", "s", "a", "pepe", "alvaro", "distrusts", "", "b"])
    relations_screen(ctx, "s")
    assert sum("tendrás que empezar de nuevo la Preparación" in prompt for prompt in reader.prompts) == 1
    assert len(rel.get_relations("s").relations) == 2


def test_without_a_run_there_is_no_confirmation(make_v2: Any) -> None:
    make_v2("s")
    ctx, reader = make_ctx(["a", "alvaro", "pepe", "trusts", "", "b"])
    relations_screen(ctx, "s")
    assert not any("tendrás que empezar de nuevo la Preparación" in prompt for prompt in reader.prompts)


def test_propose_reviews_one_at_a_time_and_saves_only_what_is_accepted(make_v2: Any) -> None:
    make_v2("s")
    reply = json.dumps(
        [
            {"source": "alvaro", "target": "pepe", "kind": "distrusts", "note": "uno"},
            {"source": "pepe", "target": "alvaro", "kind": "rival", "note": "dos"},
        ]
    )
    runtime = FakeRuntime({"one_shot": [reply]})
    ctx, _ = make_ctx(["p", "s", "n", "b"], runtime=runtime)
    relations_screen(ctx, "s")
    stored = rel.get_relations("s")
    assert [r.pair for r in stored.relations] == [("alvaro", "pepe")] and stored.relations[0].origin == "llm"
    assert "No verá lo que solo sabe cada uno" in " ".join(screen_text(ctx).split())
    assert "Ideas aceptadas: 1 de 2" in screen_text(ctx)
    assert all("Secreto" not in prompt for _, prompt in runtime.calls)


def test_propose_with_the_demo_runtime_and_edit_before_accepting(make_v2: Any) -> None:
    make_v2("s")
    ctx, _ = make_ctx(["p", "e", "rival", "retocada", "s", "b"], runtime=demo_runtime())
    relations_screen(ctx, "s")
    held = rel.get_relations("s").between("alvaro", "pepe")
    assert held is not None and held.kind.value == "rival" and held.note == "retocada"


def test_a_proposal_does_not_replace_a_user_relation(make_v2: Any) -> None:
    make_v2("s")
    rel.set_relation("s", "alvaro", "pepe", "trusts", "mía")
    ctx, _ = make_ctx(["p", "b"], runtime=demo_runtime())  # the demo proposes alvaro -> pepe
    relations_screen(ctx, "s")
    held = rel.get_relations("s").between("alvaro", "pepe")
    assert held is not None and held.kind.value == "trusts" and held.origin == "user"
    assert "ya tiene una relación fijada por ti" in screen_text(ctx)


def test_an_edited_proposal_is_saved_as_the_users_own(make_v2: Any) -> None:
    make_v2("s")
    ctx, _ = make_ctx(["p", "e", "rival", "retocada", "s", "b"], runtime=demo_runtime())
    relations_screen(ctx, "s")
    held = rel.get_relations("s").between("alvaro", "pepe")
    assert held is not None and held.origin == "user"
