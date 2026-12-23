"""The theme applied across the screens: styled segments in colour, no escape code in plain mode."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from rich.text import Text

from src.errors import NotFound
from src.ui import console as ui_console
from src.ui import texts
from src.ui.tui.context import DETAILS_PROMPT, details_prompt
from src.ui.tui.hub import run_tui
from tests.tui_helpers import (
    RESET,
    ScriptedReader,
    color_ctx,
    make_ctx,
    raw_output,
    screen_text,
    style_code,
)

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def spans(text: Text) -> list[tuple[str, str]]:
    return [(text.plain[s.start : s.end], str(s.style)) for s in text.spans]


# ------------------------------------------------------------------ plain mode: never an escape code


def test_the_main_screens_print_no_escape_code_in_plain_mode(data_root: Path, make_v2: Callable[..., Any]) -> None:
    from src.ui.tui.cast_screen import cast_screen, edit_flow
    from src.ui.tui.result_screen import result_screen
    from src.ui.tui.situation_screen import situation_screen

    make_v2("uno")
    ctx, _ = make_ctx(["6", "", "2", "1", "m", "", "q", "b", "q"], plain=True)  # help, topic list, workspace, more
    run_tui(ctx)
    for screen, answers in (
        (cast_screen, ["b"]),
        (situation_screen, ["b"]),
        (result_screen, ["b"]),
        (lambda c, s: edit_flow(c, s), ["1", "q"]),  # the review list
    ):
        sub, _ = make_ctx(answers, plain=True)
        screen(sub, "uno")
        assert "\x1b" not in raw_output(sub) and screen_text(sub).strip()
    errors, _ = make_ctx([""], plain=False)  # the friendly error is also plain when the console is
    errors.error(NotFound("falta", code="persona_not_found"))
    assert "\x1b" not in raw_output(errors) and "Pulsa Enter para crearlo ahora." in screen_text(errors)
    assert "\x1b" not in raw_output(ctx) and "Lo siguiente" in screen_text(ctx)


def test_a_reader_never_gets_a_coloured_prompt_in_plain_mode_or_on_a_pipe() -> None:
    seen: list[dict[str, Any]] = []

    class StyledReader(ScriptedReader):
        supports_styled = True

        def __call__(self, prompt: str, completions: Any = None, **kwargs: Any) -> str:
            seen.append({"prompt": prompt, **kwargs})
            return super().__call__(prompt, completions)

    ctx, _ = make_ctx([], plain=True)
    ctx.prompter._read = StyledReader(["Ana"])
    assert ctx.prompter.ask_line("Nombre") == "Ana"
    assert seen == [{"prompt": "Nombre (escribe b para volver): "}] or "styled" not in seen[0]
    color, _ = color_ctx([])
    color.prompter._read = StyledReader(["Ana"])
    color.prompter.ask_line("Nombre")
    assert "\x1b[" in seen[1]["styled"] and ANSI.sub("", seen[1]["styled"]) == seen[1]["prompt"]


# ------------------------------------------------------------------ menus, footer, panel


def test_menu_numbers_are_keys_and_the_footer_keys_are_keys(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("uno")
    ctx, _ = color_ctx(["q"])
    run_tui(ctx)
    out = raw_output(ctx)
    key = style_code("key")
    assert f"{key}1){RESET} Empezar un tema de debate nuevo" in out  # the number is a key, the label is normal
    assert f"{key}?{RESET}" in out and f"{key}B{RESET}" not in out  # the hub has no "B Volver"
    assert f"{style_code('next')}Pulsa Enter para seguir con 'uno'" in out  # the recommended step stands out


def test_the_footer_keys_are_keys_and_their_words_are_dim() -> None:
    text = ui_console.keys_text(f"Enter Seguir · {texts.GUIDED_FOOTER_MORE} · {texts.GUIDED_FOOTER_HELP} · {texts.GUIDED_FOOTER_BACK}", dim_labels=True)
    assert text.plain == "Enter Seguir · M Más opciones · ? Ayuda · B Volver"
    keys = [piece for piece, style in spans(text) if style == "key"]
    assert keys == ["Enter", "M", "?", "B"]
    assert [piece for piece, style in spans(text) if style == "hint" and piece != " · "] == [
        " Seguir", " Más opciones", " Ayuda", " Volver",
    ]


def test_a_sentence_that_starts_with_a_word_is_not_read_as_a_key() -> None:
    text = ui_console.keys_text("Pulsa Enter para seguir · D Detalles técnicos")
    assert [piece for piece, style in spans(text) if style == "key"] == ["D"]


def test_the_details_prompt_keeps_its_text_and_highlights_its_keys() -> None:
    prompt = details_prompt()
    assert prompt.plain == f"{DETAILS_PROMPT}: "
    assert [piece for piece, style in spans(prompt) if style == "key"] == ["Enter", "D"]


# ------------------------------------------------------------------ status words and errors


def test_saved_and_added_lines_are_ok_and_pending_ones_are_pending() -> None:
    ctx, _ = color_ctx([])
    ctx.say(texts.SAVED_CHARACTER.format(name="Ana"))
    ctx.say(texts.ADDED_TO_TOPIC_SHORT)
    ctx.say("Todavía no lo miraste.")
    ctx.say("Cancelado: no se creó nada.")
    ctx.say("Un texto cualquiera.")
    out = raw_output(ctx)
    assert f"{style_code('ok')}Guardado: Ana.{RESET}" in out
    assert f"{style_code('ok')}Añadido al tema.{RESET}" in out
    assert f"{style_code('pending')}Todavía no lo miraste.{RESET}" in out
    assert f"{style_code('hint')}Cancelado: no se creó nada.{RESET}" in out
    assert "\x1b" not in out.split("Un texto cualquiera.")[0].rsplit("\n", 1)[-1]
    assert ANSI.sub("", out).count("\n") == 5


def test_long_or_multiline_text_is_never_coloured() -> None:
    assert ui_console.line_style("Guardado: " + "x" * 300) == ""
    assert ui_console.line_style("Guardado: uno\ndos") == ""
    assert ui_console.line_style("! algo falta") == "warn"


def test_the_friendly_error_shows_its_next_step_in_next_and_its_details_dim() -> None:
    ctx, reader = color_ctx(["d"])
    ctx.error(NotFound("No existe", code="persona_not_found", details="detalle técnico"))
    out = raw_output(ctx)
    assert f"{style_code('err')}Error:{RESET} No encontré ese personaje." in out
    assert f"{style_code('next')}Pulsa Enter para crearlo ahora.{RESET}" in out
    assert f"{style_code('hint')}detalle técnico{RESET}" in out
    assert reader.prompts[-1] == f"{DETAILS_PROMPT}: "


def test_the_plain_error_has_no_style_and_the_same_words() -> None:
    ctx, _ = make_ctx([""], plain=False)  # a console that is not a terminal (a pipe) gets no colour either
    ctx.error(NotFound("No existe", code="persona_not_found"))
    assert "Pulsa Enter para crearlo ahora." in screen_text(ctx)
    assert "\x1b" not in raw_output(ctx)


# ------------------------------------------------------------------ characters and scales


def test_the_review_list_colours_the_name_and_marks_scale_words(data_root: Path, real_cast: Path) -> None:
    from src.domain.persona import check_persona
    from src.storage.paths import DataLayout
    from src.storage.personas import PersonaStore
    from src.ui.tui.cast_screen import review_list

    check = PersonaStore(DataLayout(data_root)).load("alvaro")
    lines = review_list(dict(check.raw), check_persona(dict(check.raw)), "agent.2")
    heading = lines[0]
    assert heading.plain == f"Revisa a {check.persona.name}"
    assert (check.persona.name, "agent.2") in spans(heading)
    assert spans(lines[8])[0] == ("8)", "key")  # the numbers are keys
    persuasion = next(line for line in lines if line.plain.startswith("  9)") or "Se deja convencer" in line.plain)
    word = scales_word(check.persona.persuasibility)
    assert (word, "emphasis") in spans(persuasion) and (f" ({check.persona.persuasibility})", "hint") in spans(persuasion)


def scales_word(value: int) -> str:
    from src.ui import scales

    return scales.word_for("persuasibility", value)


def test_the_review_list_marks_a_missing_value_as_pending_and_escapes_markup(data_root: Path) -> None:
    from src.domain.persona import check_persona
    from src.ui.tui.cast_screen import review_list

    draft = {"slug": "x", "name": "Ana [red]rojo[/red]", "archetype": "a"}
    check = check_persona(draft)
    lines = review_list(draft, check)
    assert lines[0].plain == "Revisa a Ana [red]rojo[/red]"
    assert any(style == "pending" for line in lines for _, style in spans(line))  # defaulted fields need a look


def test_the_cast_screen_colours_each_character_by_its_place_in_the_topic(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    from src.ui.tui.cast_screen import cast_screen

    make_v2("uno")  # alvaro first, pepe second
    ctx, _ = color_ctx(["b"])
    cast_screen(ctx, "uno")
    out = raw_output(ctx)
    assert f"{style_code('agent.0')}Álvaro" in out
    assert f"{style_code('agent.1')}Pepe" in out
    assert style_code("crumb.current") in out  # the breadcrumb is on this screen too


def test_a_picker_shows_names_in_their_colour_and_keeps_the_numbers_as_keys(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    from src.ui.tui.names import named

    make_v2("uno")
    ctx, _ = color_ctx(["1"])
    chosen = ctx.prompter.choose("¿Quién?", [("alvaro", named("uno", "alvaro", "Álvaro")), ("pepe", named("uno", "pepe", "Pepe", "  (falta)"))])
    assert chosen == "alvaro"
    out = raw_output(ctx)
    assert f"{style_code('key')}1){RESET} {style_code('agent.0')}Álvaro" in out
    assert f"{style_code('agent.1')}Pepe{RESET}{style_code('pending')}  (falta){RESET}" in out


def test_topic_rows_use_ok_for_ready_and_pending_for_missing_steps() -> None:
    from src.ui.tui.names import topic_label

    ready = topic_label("Mi tema", "todo listo")
    missing = topic_label("Mi tema", "te falta: escribir la descripción")
    assert ready.plain == "Mi tema · todo listo" and ("todo listo", "ok") in spans(ready)
    assert missing.plain == "Mi tema · te falta: escribir la descripción"
    assert ("te falta: escribir la descripción", "pending") in spans(missing)


def test_user_text_with_brackets_never_breaks_a_screen(data_root: Path, make_v2: Callable[..., Any]) -> None:
    from src.ui.tui.names import named

    make_v2("uno")
    ctx, _ = color_ctx(["1"])
    ctx.prompter.choose("¿Quién?", [("a", named("uno", "a", "[/bold] Ana [red]"))])
    ctx.say("Guardado: [/bold] Ana [red].")
    assert "[/bold] Ana [red]" in ANSI.sub("", raw_output(ctx))


# ------------------------------------------------------------------ word scales and prompts


def test_a_scale_value_has_its_word_emphasised_and_its_number_dim() -> None:
    value = ui_console.scale_text("poco", 3)
    assert value.plain == "poco (3)"
    assert spans(value) == [("poco", "emphasis"), (" (3)", "hint")]


def test_a_prompt_has_a_bold_question_and_a_dim_hint() -> None:
    prompt = ui_console.prompt_text("¿Cuántos?", " (1-12) [4]").append(": ")
    assert prompt.plain == "¿Cuántos? (1-12) [4]: "
    assert spans(prompt) == [("¿Cuántos?", "bold"), (" (1-12) [4]", "hint")]


# ------------------------------------------------------------------ results, setup, help


def test_the_hub_help_has_keys_and_a_title() -> None:
    from src.ui.tui.hub import HELP

    text = ui_console.help_text(HELP)
    assert text.plain == HELP
    pieces = spans(text)
    assert ("Cómo funciona", "title") in pieces
    assert ("1. Tema", "key") in pieces and ("5. Resultado", "key") in pieces


# ------------------------------------------------------------------ review fixes


def test_user_text_in_the_block_fallback_is_never_given_a_status_colour() -> None:
    ctx, _ = color_ctx([".fin"])
    ctx.prompter.ask_multiline("Listo para el debate", initial="Listo para empezar: Guardado todo.")
    out = raw_output(ctx)
    assert "Listo para el debate" in ANSI.sub("", out) and "Listo para empezar" in ANSI.sub("", out)
    assert style_code("ok") not in out
    ctx.echo("Guardado: nada")
    assert style_code("ok") not in raw_output(ctx)


def test_the_coloured_prompt_cannot_carry_escape_or_control_characters() -> None:
    prompt = ui_console.prompt_text("¿Qué\x1b[31m hago?\x07", " [x\x00]").append(": ")
    out = ui_console.ansi_prompt(prompt)
    assert "\x1b[31m" not in out and "\x07" not in out and "\x00" not in out
    assert ANSI.sub("", out) == "¿Qué[31m hago? [x]: "
    assert re.fullmatch(r"a\s+b", ui_console.ansi_prompt(Text("a\tb")))  # a tab is kept (rich expands it)


def test_next_is_a_different_colour_from_the_keys_and_from_ok() -> None:
    assert style_code("next") != style_code("key") and style_code("next") != style_code("ok")


def test_a_character_keeps_its_topic_colour_in_the_picker_table(data_root: Path, make_v2: Callable[..., Any]) -> None:
    from src.ui.tui.situation_screen import pick_personas

    make_v2("uno", agents=("pepe", "alvaro"))
    ctx, _ = color_ctx(["b"])
    try:
        pick_personas(ctx, exclude=[], topic="uno")
    except Exception:
        pass
    out = raw_output(ctx)
    assert f"{style_code('agent.0')}Pepe" in out and f"{style_code('agent.1')}Álvaro" in out
