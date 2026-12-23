"""Start screen navigation: situation list with status, open workspace, new, tools, help, quit."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from src.services import situations as situation_service
from src.services._common import resolve_layout
from src.ui.tui.hub import run_tui
from tests.tui_helpers import make_ctx, screen_text


def test_the_start_screen_lists_each_situation_with_its_progress(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("uno")
    make_v2("dos", private=False)
    ctx, _ = make_ctx(["2", "b", "q"])  # "Seguir con un tema que ya tengo" lists the topics
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    assert "uno" in text and "dos" in text
    assert "uno · te falta: preparar a los personajes" in text
    assert "dos · te falta: escribir lo que solo sabe Álvaro" in text
    assert "pasos" not in text and "slug" not in text.lower()


def test_a_number_opens_the_workspace_of_that_situation(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("uno")
    ctx, _ = make_ctx(["2", "1", "b", "q"])  # menu item 2, then topic number 1
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    assert "Hacer que la IA piense el punto de partida de cada personaje" in text
    assert "Lo siguiente" in text


def test_the_hub_shows_the_numbered_menu_and_enter_follows_the_latest_topic(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("uno")
    ctx, _ = make_ctx(["", "b", "q"])
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    for line in (
        "1) Empezar un tema de debate nuevo", "2) Seguir con un tema que ya tengo", "3) Copiar un tema de debate",
        "4) Probar sin inteligencia artificial", "5) Más opciones", "6) Ayuda", "7) Salir",
    ):
        assert line in text
    assert "Pulsa Enter para seguir con 'uno'" in text
    assert "Paso" not in text and "Lo siguiente" in text
    assert "n) " not in text and "q) " not in text  # the letters are hidden shortcuts


def test_enter_opens_the_topic_with_the_latest_update(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("uno")
    make_v2("dos")
    layout = resolve_layout()
    for slug, stamp in (("uno", "2026-01-01T00:00:00Z"), ("dos", "2026-01-02T00:00:00Z")):
        path = layout.situation_json(slug)
        data = json.loads(path.read_text(encoding="utf-8"))
        data["updated_at"] = stamp
        path.write_text(json.dumps(data), encoding="utf-8")
    ctx, _ = make_ctx(["", "b", "q"])
    assert run_tui(ctx) == 0
    assert "Pulsa Enter para seguir con 'dos'" in screen_text(ctx)


@pytest.mark.parametrize(
    ("letter", "marker"),
    [("t", "Mis personajes"), ("h", "sigue 5 pasos"), ("p", "")],
)
def test_the_old_hub_letters_still_work(data_root: Path, letter: str, marker: str) -> None:
    ctx, _ = make_ctx([letter, "b", "q"] if letter == "t" else [letter, "q"])
    assert run_tui(ctx) == 0
    assert marker in screen_text(ctx)


def test_b_and_numbers_at_the_hub(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("uno")
    ctx, _ = make_ctx(["b", "7"])  # b does nothing; 7 is "Salir"
    assert run_tui(ctx) == 0
    ctx, _ = make_ctx(["uno", "b", "q"])  # a typed slug still opens the topic
    assert run_tui(ctx) == 0
    assert "Falta" in screen_text(ctx) or "pasos" in screen_text(ctx)


def test_an_empty_start_screen_invites_to_create_a_situation(data_root: Path) -> None:
    ctx, _ = make_ctx(["q"])
    assert run_tui(ctx) == 0
    assert "Un tema de debate es la situación que quieres simular" in screen_text(ctx)
    assert "Pulsa Enter para crear el primero" in screen_text(ctx)
    ctx, reader = make_ctx(["", KeyboardInterrupt, "q"])  # Enter opens the creation flow
    assert run_tui(ctx) == 0
    assert len(reader.prompts) == 3  # the start screen, the first question of the creation flow, the start screen


def test_ctrl_c_at_the_start_screen_asks_to_quit(data_root: Path) -> None:
    ctx, reader = make_ctx([KeyboardInterrupt, "n", "q"])  # "no" keeps the app open
    assert run_tui(ctx) == 0
    assert any("¿Salir del programa?" in prompt for prompt in reader.prompts)
    ctx, _ = make_ctx([KeyboardInterrupt, "s"])
    assert run_tui(ctx) == 0


def test_eof_quits_and_unknown_input_is_rejected(data_root: Path) -> None:
    ctx, _ = make_ctx(["???", "h"])  # then EOF
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    assert "No entendí esa opción" in text and "sigue 5 pasos" in text


def test_ctrl_c_inside_a_workspace_returns_to_the_start_screen(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("uno")
    ctx, _ = make_ctx(["", KeyboardInterrupt, "q"])
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    assert text.count("¿Qué quieres hacer?") == 2  # the start screen was shown again
    assert "Volviste atrás. Lo que ya estaba guardado se conserva." in text


def test_creating_a_situation_from_the_start_screen_opens_its_workspace(
    data_root: Path, real_cast: Path
) -> None:
    answers = ["n", "vacia", "Mesa nueva", "alvaro, pepe", "El brief", ".fin", "n", "n", "b", "q"]
    ctx, _ = make_ctx(answers)
    assert run_tui(ctx) == 0
    assert situation_service.get("mesa-nueva").agents == ["alvaro", "pepe"]
    assert "Escribir lo que solo sabe Álvaro" in screen_text(ctx)


def test_tools_open_from_the_start_screen(data_root: Path, real_cast: Path) -> None:
    ctx, _ = make_ctx(["t", "1", "1", "b", "q"])  # tools > Mis personajes > Ver mis personajes
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    assert "Herramientas" in text and "Álvaro" in text and "Elena Marchetti" in text
    assert "elena-marchetti" not in text
