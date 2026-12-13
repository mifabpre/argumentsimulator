"""Start screen navigation: situation list with status, open workspace, new, tools, help, quit."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from src.services import situations as situation_service
from src.ui.tui.hub import run_tui
from tests.tui_helpers import make_ctx, screen_text


def test_the_start_screen_lists_each_situation_with_its_progress(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("uno")
    make_v2("dos", private=False)
    ctx, _ = make_ctx(["q"])
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    assert "uno" in text and "dos" in text
    assert "2/5 pasos · siguiente: Generar los briefings" in text
    assert "1/5 pasos · siguiente: Escribir el conocimiento privado de alvaro" in text


def test_a_number_opens_the_workspace_of_that_situation(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("uno")
    ctx, _ = make_ctx(["1", "b", "q"])
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    assert "Siguiente paso sugerido: Generar los briefings" in text
    assert text.count("Siguiente paso sugerido") == 1


def test_an_empty_start_screen_invites_to_create_a_situation(data_root: Path) -> None:
    ctx, _ = make_ctx(["q"])
    assert run_tui(ctx) == 0
    assert "Todavía no hay situaciones" in screen_text(ctx)


def test_ctrl_c_at_the_start_screen_asks_to_quit(data_root: Path) -> None:
    ctx, reader = make_ctx([KeyboardInterrupt, "n", "q"])  # "no" keeps the app open
    assert run_tui(ctx) == 0
    assert any("¿Salir de la aplicación?" in prompt for prompt in reader.prompts)
    ctx, _ = make_ctx([KeyboardInterrupt, "s"])
    assert run_tui(ctx) == 0


def test_eof_quits_and_unknown_input_is_rejected(data_root: Path) -> None:
    ctx, _ = make_ctx(["???", "h"])  # then EOF
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    assert "Opción no reconocida" in text and "5 pasos fijos" in text


def test_ctrl_c_inside_a_workspace_returns_to_the_start_screen(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("uno")
    ctx, _ = make_ctx(["1", KeyboardInterrupt, "q"])
    assert run_tui(ctx) == 0
    assert screen_text(ctx).count("Situaciones") == 2  # the start screen was shown again


def test_creating_a_situation_from_the_start_screen_opens_its_workspace(
    data_root: Path, real_cast: Path
) -> None:
    answers = ["n", "vacia", "Mesa nueva", "alvaro, pepe", "El brief", ".fin", "n", "n", "b", "q"]
    ctx, _ = make_ctx(answers)
    assert run_tui(ctx) == 0
    assert situation_service.get("mesa-nueva").agents == ["alvaro", "pepe"]
    assert "Escribir el conocimiento privado de alvaro" in screen_text(ctx)


def test_tools_open_from_the_start_screen(data_root: Path, real_cast: Path) -> None:
    ctx, _ = make_ctx(["t", "1", "b", "q"])
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    assert "Herramientas" in text and "alvaro" in text and "elena-marchetti" in text
