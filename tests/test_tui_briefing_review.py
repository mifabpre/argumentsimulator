"""Briefing step: overrides, building with progress, per-agent review, re-run, interruptions."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from src.llm.fake import FakeRuntime
from src.services import briefing as briefing_service
from src.services import overrides as override_service
from src.services.workspace import workspace_status
from src.storage.runs import RunStore
from src.ui.tui.briefing_review import briefing_screen
from tests.tui_helpers import make_ctx, screen_text


def reply(stance: str = "a favor", confidence: int = 60, opinion: str = "Opinión de la IA.") -> str:
    return json.dumps({"opinion": opinion, "initial_stance": stance, "initial_confidence": confidence})


def build(slug: str = "s", replies: int = 2) -> FakeRuntime:
    runtime = FakeRuntime({"one_shot": [reply(opinion=f"IA {i}") for i in range(replies)]})
    briefing_service.build_briefings(slug, runtime)
    return runtime


def test_overrides_are_set_before_building_and_win_over_the_model(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    # o -> alvaro -> postura -> en contra -> alvaro -> confianza -> 90 -> back out
    ctx, _ = make_ctx(["o", "alvaro", "stance", "en contra", "alvaro", "confidence", "90", "b", "b"])
    briefing_screen(ctx, "s")
    fixed = override_service.get_overrides("s").for_agent("alvaro")
    assert fixed.stance == "en contra" and fixed.confidence == 90 and fixed.opinion is None

    runtime = FakeRuntime({"one_shot": [reply("a favor", 10), reply("a favor", 10)]})
    ctx, _ = make_ctx(["g", "b"], runtime=runtime)
    briefing_screen(ctx, "s")
    got = briefing_service.review_get("s", "alvaro")
    assert (got.initial_stance, got.initial_confidence) == ("en contra", 90)


def test_building_shows_n_of_total_progress_with_elapsed_time(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    runtime = FakeRuntime({"one_shot": [reply(), reply()]})
    ctx, _ = make_ctx(["g", "b"], runtime=runtime)
    briefing_screen(ctx, "s")
    text = screen_text(ctx)
    assert "[1/2] Álvaro está pensando" in text and "[2/2] Pepe está pensando" in text
    assert text.count("terminado en 00:") == 2
    assert "Listo: se guardó lo que piensa cada personaje al empezar (2)." in text


def test_a_failed_briefing_is_reported_and_only_the_failed_one_is_retried(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    runtime = FakeRuntime({"one_shot": [reply(), "basura"]})
    ctx, _ = make_ctx(["g", "b"], runtime=runtime)
    briefing_screen(ctx, "s")
    assert "No pude hacer pensar a" in screen_text(ctx)
    assert workspace_status("s").step("briefing").reason_es.startswith("1 fallido")

    retry = FakeRuntime({"one_shot": [reply("en contra", 40)]})
    ctx, _ = make_ctx(["g", "b"], runtime=retry)
    briefing_screen(ctx, "s")
    assert len(retry.calls) == 1  # alvaro already had a good one
    assert briefing_service.review_get("s", "pepe").ok


def test_review_edits_opinion_stance_and_confidence_and_accepts(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    build()
    answers = [
        "r",
        "e", "Opinión corregida a mano", ".fin",   # alvaro: edit opinion
        "p", "en contra",                            # change stance
        "c", "33",                                   # change confidence
        "a",                                         # accept -> next agent
        "a",                                         # pepe: accept as is
        "b",
    ]
    ctx, _ = make_ctx(answers)
    briefing_screen(ctx, "s")
    alvaro = briefing_service.review_get("s", "alvaro")
    assert alvaro.opinion == "Opinión corregida a mano"
    assert (alvaro.initial_stance, alvaro.initial_confidence) == ("en contra", 33)
    assert all(alvaro.sources[k].value == "edited" for k in ("opinion", "stance", "confidence"))
    assert alvaro.reviewed and briefing_service.review_get("s", "pepe").reviewed
    assert workspace_status("s").step("briefing").state == "hecho"
    text = screen_text(ctx)
    assert "Lo que piensa Álvaro:" in text and "Lo decidió: lo cambiaste tú" in text


def test_regenerating_a_reviewed_briefing_asks_first(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    build()
    briefing_service.accept("s", "alvaro")
    runtime = FakeRuntime({"one_shot": [reply(opinion="Nueva IA")]})
    ctx, reader = make_ctx(["r", "g", "n", "s", "s", "b"], runtime=runtime)  # no; then next, next
    briefing_screen(ctx, "s")
    assert any("¿Quieres que la IA lo piense otra vez? Perderás tus cambios." in prompt for prompt in reader.prompts)
    assert runtime.calls == []
    assert briefing_service.review_get("s", "alvaro").opinion == "IA 0"

    ctx, _ = make_ctx(["r", "g", "s", "s", "s", "b"], runtime=runtime)  # yes
    briefing_screen(ctx, "s")
    assert briefing_service.review_get("s", "alvaro").opinion == "Nueva IA"


def test_rerun_asks_for_confirmation_and_does_nothing_on_no(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    build()
    runtime = FakeRuntime({"one_shot": [reply(), reply()]})
    ctx, reader = make_ctx(["n", "n", "b"], runtime=runtime)
    briefing_screen(ctx, "s")
    assert runtime.calls == [] and any("Empezar de nuevo con los cambios" in prompt for prompt in reader.prompts)
    assert RunStore(__import__("src.services._common", fromlist=["x"]).resolve_layout()).list_run_ids("s") == ["r001"]

    ctx, _ = make_ctx(["n", "s", "b"], runtime=runtime)
    briefing_screen(ctx, "s")
    assert len(runtime.calls) == 2
    assert RunStore(__import__("src.services._common", fromlist=["x"]).resolve_layout()).list_run_ids("s") == ["r001", "r002"]


def test_interrupting_a_build_keeps_the_briefings_already_generated(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    runtime = FakeRuntime({"one_shot": [reply(), KeyboardInterrupt()]})
    ctx, _ = make_ctx(["g", "b"], runtime=runtime)
    briefing_screen(ctx, "s")
    assert "Paraste la preparación. Lo que ya estaba hecho está guardado." in screen_text(ctx)
    assert briefing_service.review_get("s", "alvaro").ok
    assert runtime.closed


def test_ctrl_c_in_the_menu_goes_up_one_level(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    ctx, _ = make_ctx([KeyboardInterrupt])
    briefing_screen(ctx, "s")  # returns instead of raising
