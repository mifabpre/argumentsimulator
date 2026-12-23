"""Workspace screen: the 5-step checklist, ONE suggested action, Enter runs it, tools stay separate."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from src.llm.fake import FakeRuntime
from src.services import situations as situation_service
from src.services.workspace import workspace_status
from src.storage.situations import SituationStore
from src.ui import texts
from src.ui.tui.briefing_review import briefing_screen
from src.ui.tui.cast_screen import cast_screen
from src.ui.tui.names import agent_names
from src.ui.tui.situation_screen import new_situation, situation_screen
from src.ui.tui.workspace import workspace_screen
from tests.test_service_workspace import SCENARIOS
from tests.tui_helpers import make_ctx, screen_text

LABELS = ["Tema", "Personajes", "Preparación", "Debate", "Resultado"]
SYMBOLS = {"hecho": "✔ hecho", "pendiente": "… pendiente", "bloqueado": "✖ bloqueado"}


@pytest.mark.parametrize(("prepare", "states", "action_key"), SCENARIOS)
def test_panel_shows_each_step_state_with_symbol_and_exactly_one_suggested_action(
    prepare: Callable[..., None], states: list[str], action_key: str,
    data_root: Path, make_v2: Callable[..., Any],
) -> None:
    prepare(data_root, make_v2)
    status = workspace_status("s")
    ctx, _ = make_ctx(["b"])
    workspace_screen(ctx, "s")
    text = screen_text(ctx)

    rows = re.findall(r"^[│ ]*([1-5])\. (✔ hecho|… pendiente|✖ bloqueado)\s+(\S+)", text, flags=re.M)
    assert [(n, state, label) for n, state, label in rows] == [
        (str(i), SYMBOLS[state], label)
        for i, (state, label) in enumerate(zip(states, LABELS, strict=True), start=1)
    ]
    assert text.count("Lo siguiente") == 1
    assert texts.action_label(status.next_action, agent_names("s")) in text
    assert "Pulsa Enter para continuar" in text
    assert "Enter Seguir con lo que toca · M Más opciones · ? Ayuda · B Volver" in text
    assert "Ir a un paso" not in text  # the old menu line shows only after m


def test_blocked_and_pending_steps_say_why(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    (data_root / "cast" / "pepe.json").unlink()
    ctx, _ = make_ctx(["b"])
    workspace_screen(ctx, "s")
    text = screen_text(ctx)
    assert "Falta crear a: Pepe." in text
    assert "Primero completa los personajes." in text
    assert "Crear los personajes que faltan: Pepe" in text
    assert "elenco" not in text.lower() and "pepe:" not in text


def reply(i: int = 1) -> str:
    return json.dumps({"opinion": f"Opinión {i}.", "initial_stance": "a favor", "initial_confidence": 60})


def test_enter_runs_the_suggested_action_and_the_checklist_updates(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s", private=False)
    # Step 1 suggests writing alvaro's private text: Enter opens the block input, then back.
    ctx, _ = make_ctx(["", "Secreto nuevo de alvaro", ".fin", "b"])
    workspace_screen(ctx, "s")
    assert situation_service.get_private("s", "alvaro") == "Secreto nuevo de alvaro"
    text = screen_text(ctx)
    assert "Escribir lo que solo sabe Álvaro" in text
    assert "Escribir lo que solo sabe Pepe" in text  # the next screen moved on


def test_enter_on_the_briefing_step_builds_with_progress(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    runtime = FakeRuntime({"one_shot": [reply(1), reply(2)]})
    ctx, _ = make_ctx(["", "b"], runtime=runtime)
    workspace_screen(ctx, "s")
    assert [label for label, _ in runtime.calls] == ["one_shot", "one_shot"]
    text = screen_text(ctx)
    assert "[1/2] Álvaro está pensando" in text and "[2/2] Pepe está pensando" in text
    assert "terminado en" in text
    assert workspace_status("s").step("briefing").reason_es == "2 sin revisar"
    assert runtime.closed


def test_keys_1_to_5_open_the_matching_step(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    ctx, _ = make_ctx(["1", "b", "2", "b", "3", "b", "5", "b"])
    workspace_screen(ctx, "s")
    text = screen_text(ctx)
    assert "Paso 1 · Tema" in text and "Paso 2 · Personajes" in text and "Paso 3 · Preparación" in text
    assert "todavía no tiene debates" in text


def test_tools_are_reachable_only_from_the_tools_entry_not_from_the_steps(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    for screen in (situation_screen, cast_screen, briefing_screen):
        ctx, _ = make_ctx(["b"])
        screen(ctx, "s")
        assert "herramientas" not in screen_text(ctx).lower()
    ctx, _ = make_ctx(["t", "2", "b", "b", "b"])  # tools > Mis temas de debate y debates > back > back > back
    workspace_screen(ctx, "s")
    text = screen_text(ctx)
    assert "Herramientas" in text  # the submenu title, opened with t
    assert "Volver a ver un debate guardado" in text


def test_ctrl_c_in_the_workspace_goes_up_one_level_and_keeps_the_data(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s", private=False)
    ctx, _ = make_ctx(["1", KeyboardInterrupt, KeyboardInterrupt])
    workspace_screen(ctx, "s")  # Ctrl+C in the step menu, then Ctrl+C in the workspace: returns
    assert SituationStore(__import__("src.services._common", fromlist=["x"]).resolve_layout()).read_brief("s")


def test_unknown_answers_are_rejected_without_leaving(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    ctx, _ = make_ctx(["zzz", "b"])
    workspace_screen(ctx, "s")
    assert "No entendí esa opción" in screen_text(ctx)


# --- save as you go -------------------------------------------------------------------------


def test_interrupting_situation_creation_keeps_what_was_confirmed(
    data_root: Path, real_cast: Path
) -> None:
    # title, pick "alvaro, pepe", then Ctrl+C while typing the brief block.
    ctx, _ = make_ctx(["Mesa de prueba", "alvaro, pepe", "linea del brief", KeyboardInterrupt])
    slug = new_situation(ctx)
    assert slug == "mesa-de-prueba"
    assert situation_service.get("mesa-de-prueba").agents == ["alvaro", "pepe"]
    assert "Lo guardado hasta ahora se conserva" in screen_text(ctx)
    status = workspace_status("mesa-de-prueba")
    assert status.next_action.key == "write_brief"  # the workspace reopens where we stopped


def test_a_new_situation_over_an_existing_one_asks_before_overwriting(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("mesa", agents=("alvaro", "pepe"))
    ctx, _ = make_ctx(["Mesa", "1", KeyboardInterrupt])  # "Poner otro nombre", then Ctrl+C
    assert new_situation(ctx) is None
    assert situation_service.get("mesa").agents == ["alvaro", "pepe"]
    text = screen_text(ctx)
    assert "Ya tienes un tema de debate con ese nombre ('mesa'). ¿Qué quieres hacer?" in text
    assert "1) Poner otro nombre" in text and "2) Reemplazarlo. Se reemplazan sus personajes" in text
    assert "Sus debates guardados" in text and "se conservan." in text.replace("\n", " ")


def test_a_new_name_after_the_clash_creates_a_new_topic_and_replace_keeps_the_debates(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("mesa", agents=("alvaro", "pepe"))
    ctx, _ = make_ctx(["Mesa", "1", "Mesa dos", "alvaro, pepe", ".fin", "n", "n"])
    assert new_situation(ctx) == "mesa-dos"
    ctx, _ = make_ctx(["Mesa", "2", "pepe, alvaro", "s", ".fin", "n", "n"])
    assert new_situation(ctx) == "mesa"
    assert situation_service.get("mesa").agents == ["pepe", "alvaro"]


def test_replacing_an_existing_brief_asks_and_does_nothing_on_no(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s", brief="Brief original")
    ctx, reader = make_ctx(["1", "brief", "Otro brief", ".fin", "n", "b", "b"])
    workspace_screen(ctx, "s")
    store = SituationStore(__import__("src.services._common", fromlist=["x"]).resolve_layout())
    assert store.read_brief("s").strip() == "Brief original"
    assert any("Ya hay una descripción. ¿Reemplazarla?" in prompt for prompt in reader.prompts)


def test_replacing_private_text_confirms_and_yes_replaces(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    ctx, _ = make_ctx(["1", "private", "1", "Nuevo secreto", ".fin", "s", "b", "b"])
    workspace_screen(ctx, "s")
    assert situation_service.get_private("s", "alvaro") == "Nuevo secreto"
