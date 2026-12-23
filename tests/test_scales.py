"""Phase 14: personality as words (scales, review screen, number adjust, lists, compare, interview)."""

from __future__ import annotations

import io
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from src.domain.persona import NUMERIC_PARAMS, check_persona, persona_hash
from src.ui import scales, texts
from src.ui.console import make_console
from src.ui.input import Back, Prompter
from src.ui.tui.cast_screen import _issue_lines, review_persona
from tests.tui_helpers import ScriptedReader, make_ctx, screen_text

LUCIA: dict[str, Any] = {
    "slug": "lucia", "name": "Lucía", "archetype": "jurista", "description": "d", "values": ["orden"],
    "speaking_style": "pausado", "red_lines": ["no mentir"], "background": "x",
    "persuasibility": 4, "assertiveness": 6, "verbosity": 3, "emotionality": 2, "argument_style": "authority",
    "params_reviewed": False,
}


def saved(data_root: Path) -> dict[str, Any]:
    return json.loads((data_root / "cast" / "lucia.json").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- the scales


@pytest.mark.parametrize("param", NUMERIC_PARAMS)
def test_each_value_has_exactly_one_word_and_each_fixed_value_is_in_its_range(param: str) -> None:
    scale = scales.SCALES[param]
    assert len(scale.words) == 5 and len(set(scale.words)) == 5
    covered = [number for low, high in scale.ranges for number in range(low, high + 1)]
    assert covered == list(range(11))  # no gap and no overlap
    for value in range(11):
        assert scales.word_for(param, value) in scale.words
        assert sum(low <= value <= high for low, high in scale.ranges) == 1
    for (low, high), fixed in zip(scale.ranges, scale.set_values, strict=True):
        assert low <= fixed <= high
    assert scales.describe(param, 3) == f"{scale.words[1]} (3)"


def test_a_word_keeps_a_value_that_is_already_in_its_range() -> None:
    assert scales.value_for_word("persuasibility", 2, current=6) == 6  # "normal" keeps 6
    assert scales.value_for_word("persuasibility", 1, current=6) == 3  # "poco" sets 3
    assert scales.value_for_word("persuasibility", 4, current=None) == 10
    assert [scales.word_for("verbosity", n) for n in (0, 1, 2, 3, 4, 6, 7, 8, 9, 10)] == [
        "muy poco", "muy poco", "poco", "poco", "normal", "normal", "bastante", "bastante", "mucho", "mucho",
    ]


# --------------------------------------------------------------------------- the review screen


def test_the_review_screen_is_a_numbered_list_in_words(data_root: Path) -> None:
    ctx, _ = make_ctx(["q"])
    assert review_persona(ctx, dict(LUCIA), existing=False) is False
    text = screen_text(ctx)
    for line in (
        "1) Nombre: Lucía", "8) Se deja convencer: normal (4)", "9) Cómo defiende su idea: normal (6)",
        "10) Cuánto habla: poco (3)", "11) Cómo razona: más con la cabeza (2)",
        "12) Cómo convence: citando a quien sabe", "13) Guardar", "14) Probar con preguntas", "15) Cancelar",
        "16) Opciones avanzadas",
    ):
        assert line in text
    assert "persuasibility" not in text and "speaking_style" not in text
    assert texts.is_plain(text)


def test_a_word_sets_the_value_of_its_range_and_13_saves(data_root: Path) -> None:
    ctx, reader = make_ctx(["8", "2", "13"])
    assert review_persona(ctx, dict(LUCIA), existing=False) is True
    assert saved(data_root)["persuasibility"] == 3
    assert any(texts.REVIEW_PROMPT in p for p in reader.prompts)


def test_the_typed_key_a_label_and_the_hidden_words_still_work(data_root: Path) -> None:
    ctx, _ = make_ctx(["persuasibility", "7", "ok"])  # the key goes straight to the number
    assert review_persona(ctx, dict(LUCIA), existing=False) is True
    assert saved(data_root)["persuasibility"] == 7
    (data_root / "cast" / "lucia.json").unlink()
    ctx, _ = make_ctx(["se deja convencer", "5", "ok"])  # the plain label opens the word list
    assert review_persona(ctx, dict(LUCIA), existing=False) is True
    assert saved(data_root)["persuasibility"] == 10
    ctx, _ = make_ctx(["q"])
    assert review_persona(ctx, dict(LUCIA), existing=False) is False
    ctx, _ = make_ctx(["entrevista", "15"])  # no model: the interview is refused, then "Cancelar"
    assert review_persona(ctx, dict(LUCIA), existing=False) is False


def test_adjust_with_numbers_shows_both_ends_asks_again_out_of_range_and_prints_the_word(data_root: Path) -> None:
    ctx, _ = make_ctx(["8", "6", "11", "7", "13"])
    assert review_persona(ctx, dict(LUCIA), existing=False) is True
    text = screen_text(ctx)
    assert "0 = no se deja convencer nunca · 10 = cambia de opinión enseguida" in text
    assert "debe estar entre 0 y 10" in text
    assert "7 = bastante" in text
    assert "Si lo subes, cambia de idea con más facilidad." in text
    assert saved(data_root)["persuasibility"] == 7


def test_the_word_list_of_a_parameter_has_the_numbers_option(data_root: Path) -> None:
    ctx, _ = make_ctx(["8", "b", "q"])
    review_persona(ctx, dict(LUCIA), existing=False)
    text = screen_text(ctx)
    for line in ("1) nada", "2) poco", "3) normal", "4) bastante", "5) mucho", "6) Ajustar con números", "Ahora: normal (4)"):
        assert line in text


def test_an_edit_through_words_that_ends_at_the_same_value_changes_nothing(data_root: Path) -> None:
    draft = {**LUCIA, "persuasibility": 6}
    before = check_persona(draft).persona
    ctx, _ = make_ctx(["8", "3", "13"])
    assert review_persona(ctx, dict(draft), existing=False) is True
    after = check_persona(saved(data_root)).persona
    assert after.persuasibility == 6
    assert persona_hash(after) == persona_hash(before)
    assert after.model_dump(exclude={"updated_at", "params_reviewed"}) == before.model_dump(
        exclude={"updated_at", "params_reviewed"}
    )


def test_the_style_is_a_numbered_pick_of_plain_phrases(data_root: Path) -> None:
    ctx, _ = make_ctx(["12", "4", "13"])
    assert review_persona(ctx, dict(LUCIA), existing=False) is True
    text = screen_text(ctx)
    assert "1) con lógica" in text and "2) con ejemplos de su vida" in text and "3) citando a quien sabe" in text
    assert saved(data_root)["argument_style"] == "ethical"


def test_a_list_field_takes_one_value_per_line_and_still_splits_on_a_semicolon(data_root: Path) -> None:
    ctx, _ = make_ctx(["4", "uno", "dos", "tres", "", "6", "a; b", "", "13"])
    assert review_persona(ctx, dict(LUCIA), existing=False) is True
    assert texts.LIST_FIELD_HELP in screen_text(ctx)
    result = saved(data_root)
    assert result["values"] == ["uno", "dos", "tres"] and result["red_lines"] == ["a", "b"]


def test_advanced_options_show_the_internal_names(data_root: Path) -> None:
    ctx, _ = make_ctx(["16", "q"])
    review_persona(ctx, dict(LUCIA), existing=False)
    text = screen_text(ctx)
    assert "persuasibility" in text and "red_lines" in text and "Nombre interno" in text


def test_an_invalid_value_is_told_in_plain_words_without_the_english_key() -> None:
    check = check_persona({**LUCIA, "persuasibility": 15, "argument_style": "xx"})
    lines = _issue_lines(check)
    assert "Se deja convencer: el valor 15 no sirve. Elige una palabra o un número del 0 al 10." in lines
    assert any(line.startswith("Cómo convence: el valor xx no sirve.") for line in lines)
    assert not any("persuasibility" in line or "persuasibilidad" in line for line in lines)
    assert all(texts.is_plain(line) for line in lines)


# --------------------------------------------------------------------------- the prompter


class ToolbarReader(ScriptedReader):
    supports_toolbar = True

    def __call__(self, prompt: str, completions: Sequence[str] | None = None, toolbar: Any = None) -> str:
        self.toolbar = toolbar
        return super().__call__(prompt, completions)


def test_the_toolbar_gives_the_word_of_each_number_and_plain_mode_is_not_used() -> None:
    console = make_console(file=io.StringIO(), plain=True, record=True, width=100)
    reader = ToolbarReader(["7"])
    prompter = Prompter(console, reader)
    assert prompter.ask_scaled_int("Cuánto habla", 0, 10, 5, lambda n: scales.word_for("verbosity", n)) == 7
    toolbar = reader.toolbar
    expected = [scales.word_for("verbosity", n) for n in range(11)]
    assert [toolbar(str(n)) for n in range(11)] == [f"= {word}" for word in expected]
    assert toolbar("") == "" and toolbar("abc") == "" and toolbar("11") == ""
    assert "7 = bastante" not in console.export_text()  # the toolbar already showed it


def test_ask_scaled_int_keeps_the_default_and_goes_back() -> None:
    console = make_console(file=io.StringIO(), plain=True, record=True, width=100)
    prompter = Prompter(console, ScriptedReader(["", "b"]))
    assert prompter.ask_scaled_int("x", 0, 10, 5, str) == 5
    with pytest.raises(Back):
        prompter.ask_scaled_int("x", 0, 10, 5, str)


# --------------------------------------------------------------------------- interview and compare


def test_the_interview_table_shows_words_with_numbers() -> None:
    from src.ui.tui.interview_screen import _draft_table

    console = make_console(file=io.StringIO(), plain=True, record=True, width=100)
    console.print(_draft_table(check_persona(LUCIA).persona))
    text = console.export_text()
    assert "Se deja convencer" in text and "normal (4)" in text and "citando a quien sabe" in text
    assert "Cuánto habla" in text and "poco (3)" in text


def test_the_compare_tables_show_words_with_numbers_but_the_cli_keeps_the_numbers() -> None:
    from src.engine.compare import compare_records
    from src.ui.console import agent_styles
    from src.ui.render import comparison_tables
    from tests.test_compare import ID_A, ID_B, rec

    left, right = rec(ID_A), rec(ID_B)
    left.personas["ana"].persuasibility = 3
    right.personas["ana"].persuasibility = 7
    result = compare_records(left, right)

    def render(friendly: bool) -> str:
        out = io.StringIO()
        console = make_console(file=out, plain=True, width=100)
        for item in comparison_tables(result, agent_styles(result.names), friendly=friendly):
            console.print(item)
        return out.getvalue()

    friendly_text = render(True)
    assert "poco (3)" in friendly_text and "bastante (7)" in friendly_text and "Se deja convencer" in friendly_text
    technical = render(False)
    assert "persuasibilidad" in technical and "poco (3)" not in technical


def test_a_long_text_shows_as_one_short_line_in_the_review_list(data_root: Path) -> None:
    long_text = "Primera línea " + "muy larga " * 20 + "\nSegunda línea"
    ctx, _ = make_ctx(["q"])
    review_persona(ctx, {**LUCIA, "description": long_text, "background": "corto"}, existing=False)
    text = screen_text(ctx)
    assert "…" in text and "Segunda línea" not in text and "3) Cómo es (descripción): Primera línea" in text
    assert "7) Su historia: corto" in text


def test_param_words_of_a_friendly_compare_cell() -> None:
    from src.ui.render import _param_words

    assert _param_words("persuasibilidad", "3") == "poco (3)"
    assert _param_words("emocionalidad", "10") == "solo con el corazón (10)"
    assert _param_words("estilo argumental", "ético") == "con valores y ética"
    assert _param_words("persuasibilidad", "11") == "11" and _param_words("líneas rojas", "3") == "3"


def test_the_assertiveness_ends_agree_with_its_words() -> None:
    scale = scales.SCALES["assertiveness"]
    assert "calma" in scale.low_end_es and "calma" in scale.words[0]
    assert "firmeza" in scale.high_end_es and "firmeza" in scale.words[4]


def test_the_tty_toolbar_is_reset_after_each_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    import prompt_toolkit

    from src.ui.input import make_tty_reader

    seen: list[Any] = []

    class FakeSession:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.bottom_toolbar: Any = None
            self.default_buffer = type("Buffer", (), {"text": "7"})()

        def prompt(self, message: str, **kwargs: Any) -> str:
            seen.append(self.bottom_toolbar() if self.bottom_toolbar else None)
            return "x"

    monkeypatch.setattr(prompt_toolkit, "PromptSession", FakeSession)
    read = make_tty_reader()
    read("a: ", None, toolbar=lambda text: f"= {text}")
    read("b: ", None)
    assert seen == ["= 7", None]
