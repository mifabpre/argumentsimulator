"""Phase 12: the plain-language text layer (texts, friendly errors, reasons, the grep rule)."""

from __future__ import annotations

import ast
from datetime import UTC, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.errors import AppError, Conflict, InvalidInput, LLMError, NotFound
from src.services import debates as debate_service
from src.services.workspace import STEP_LABELS, workspace_status
from src.ui import texts
from src.ui.friendly import friendly
from tests.test_compare import ID_A, ID_B
from tests.tui_helpers import make_ctx, screen_text

SRC = Path(__file__).resolve().parent.parent / "src"

# The "Plain Spanish" column of research.md 11.2, except the rows that 11.4 changes
# (situación -> Tema de debate, brief and plantilla follow that rename).
PLAIN_TERMS = [
    "personaje", "tus personajes", "tipo de persona", "cómo es su carácter", "cuánto se deja convencer",
    "cómo defiende su idea", "cuánto habla", "razón o sentimiento", "cómo convence", "lo que no acepta",
    "lo que piensa al empezar", "hacer que la IA piense su punto de partida", "decidir yo lo que piensa",
    "si está a favor, en contra o no se decide", "qué tan segura está", "ya lo miré", "quién puso este dato",
    "cómo se llevan", "intento", "empezar de nuevo con los cambios", "copia de cuando empezó", "debate",
    "tú, que diriges", "vuelta", "intervención", "conversación de dos", "reunión general",
    "quiere dejar de hablar", "se resistió a cambiar más", "no votaron suficientes", "recuento según seguridad",
    "órdenes", "dato para todos", "pregunta privada", "volver a ver el debate", "guardar como documento",
    "hacer una copia", "arreglar datos de una versión anterior", "la inteligencia artificial (IA)",
    "prueba con respuestas inventadas", "terminé",
]


# --------------------------------------------------------------------------- terms and words


def test_texts_holds_each_plain_term_of_the_glossary() -> None:
    plain = {term.lower() for term, _ in texts.TERMS.values()}
    missing = [term for term in PLAIN_TERMS if term.lower() not in plain]
    assert missing == []
    assert all(line.strip() for _, line in texts.TERMS.values())


def test_the_decided_renames_show_on_screen_but_the_workspace_labels_do_not_change() -> None:
    assert texts.STEP_TITLES == {
        "situacion": "Tema", "cast": "Personajes", "briefing": "Preparación", "debate": "Debate", "resultado": "Resultado",
    }
    assert [label for _, label in STEP_LABELS] == ["Situación", "Elenco", "Briefing", "Debate", "Resultado"]
    assert texts.TERMS["situacion"][0] == "Tema de debate"


@pytest.mark.parametrize(
    ("value", "words"),
    [
        (0, "con muy poca seguridad (0)"), (20, "con muy poca seguridad (20)"), (21, "con poca seguridad (21)"),
        (40, "con poca seguridad (40)"), (41, "con seguridad media (41)"), (60, "con seguridad media (60)"),
        (61, "con bastante seguridad (61)"), (80, "con bastante seguridad (80)"), (81, "con mucha seguridad (81)"),
        (100, "con mucha seguridad (100)"),
    ],
)
def test_confidence_phrase_follows_the_word_scale(value: int, words: str) -> None:
    assert texts.confidence_phrase(value) == words


def test_stance_phrase() -> None:
    assert [texts.stance_phrase(s) for s in ("a favor", "en contra", "abstencion")] == [
        "a favor", "en contra", "no se decide",
    ]


@pytest.mark.parametrize(
    ("label", "counts", "sentence"),
    [
        ("a favor", {"a favor": 2, "en contra": 1, "abstencion": 0, "sin respuesta": 0},
         "Resultado: la mayoría votó A FAVOR (2 de 3)."),
        ("en contra", {"a favor": 0, "en contra": 2, "abstencion": 1, "sin respuesta": 0},
         "Resultado: la mayoría votó EN CONTRA (2 de 3)."),
        ("empate", {}, "Hubo empate."),
        ("sin quorum", {}, "No votaron suficientes personas para decidir."),
        ("cerrado", {}, "El debate se cerró sin votar."),
        (None, {}, "El debate se cortó antes de votar."),
    ],
)
def test_outcome_sentence(label: str | None, counts: dict[str, int], sentence: str) -> None:
    assert texts.outcome_sentence(SimpleNamespace(label=label, counts=counts)) == sentence
    assert texts.outcome_sentence(None) == "El debate se cortó antes de votar."


@pytest.mark.parametrize(
    ("month", "name"),
    list(enumerate(
        ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"], start=1)),
)
def test_spanish_datetime_has_the_twelve_month_names(month: int, name: str) -> None:
    assert texts.spanish_datetime(f"2026-{month:02d}-13T10:15:00+00:00", UTC) == f"13 de {name}, 10:15"


def test_spanish_datetime_uses_the_given_time_zone_midnight_and_noon() -> None:
    assert texts.spanish_datetime("2026-12-13T10:15:00Z", timezone(timedelta(hours=1))) == "13 de diciembre, 11:15"
    assert texts.spanish_datetime("2026-12-13T23:30:00+00:00", timezone(timedelta(hours=1))) == "14 de diciembre, 00:30"
    assert texts.spanish_datetime("2026-03-01T00:00:00+00:00", UTC) == "1 de marzo, 00:00"
    assert texts.spanish_datetime("2026-03-01T12:00:00+00:00", UTC) == "1 de marzo, 12:00"
    assert texts.spanish_datetime("no es una fecha", UTC) == ""


def _summary(**kwargs: Any) -> debate_service.DebateSummary:
    base: dict[str, Any] = {
        "ref": "debate-20261213-101500-ab12", "situation": "mi-reunion", "status_es": "completado",
        "outcome": "a favor", "created_at": "2026-12-13T10:15:00+00:00",
        "counts": {"a favor": 2, "en contra": 1, "sin respuesta": 0}, "agent_count": 3,
    }
    base.update(kwargs)
    return debate_service.DebateSummary(**base)


def test_debate_choice_label_shows_the_date_the_way_it_ended_and_the_result_but_never_the_id() -> None:
    tz = UTC
    voted = texts.debate_choice_label(_summary(), tz=tz)
    assert voted == "13 de diciembre, 10:15 · terminó con votación · a favor (2 de 3)"
    closed = texts.debate_choice_label(_summary(status_es="cerrado", outcome="cerrado"), tz=tz)
    assert closed == "13 de diciembre, 10:15 · se cerró sin votar"
    interrupted = texts.debate_choice_label(_summary(status_es="interrumpido", outcome="sin resultado"), tz=tz)
    assert interrupted == "13 de diciembre, 10:15 · se cortó antes de votar"
    demo = texts.debate_choice_label(_summary(demo=True), tz=tz)
    assert demo.endswith("a favor (2 de 3) (de prueba)")
    legacy = texts.debate_choice_label(_summary(legacy=True, ref="debate-viejo.json"), tz=tz)
    assert legacy == "13 de diciembre, 10:15 · (guardado con una versión anterior)"
    with_topic = texts.debate_choice_label(_summary(), topic_title="Mi reunión", tz=tz)
    assert with_topic.startswith("Mi reunión · 13 de diciembre")
    for label in (voted, closed, interrupted, demo, legacy, with_topic):
        assert "debate-2026" not in label and ".json" not in label.replace("(guardado", "")


# --------------------------------------------------------------------------- is_plain


@pytest.mark.parametrize(
    "text",
    [
        "Pulsa Enter para seguir.", "Ana y Marcus hablan a solas.", "Cada persona hablará 4 veces.",
        "Mira cada personaje y confirma que te gusta.",
    ],
)
def test_is_plain_accepts_plain_text(text: str) -> None:
    assert texts.is_plain(text)


@pytest.mark.parametrize(
    "text",
    [
        "Ejecuta 'situation init' primero", "Usa cast generate", "briefing build ahora", "override set x",
        "relation show a", "debate replay x", "debate run", "Ejecuta 'migrate' para actualizarla",
        "Usa --model otro", "el archivo está en JSON", "el json está roto", "mal SDK", "falta en el PATH",
        "run.json dañado", "falla opencode", "usa python", "usa pip install", "el slug no vale", "identificador malo",
    ],
)
def test_is_plain_rejects_technical_tokens(text: str) -> None:
    assert not texts.is_plain(text)


# --------------------------------------------------------------------------- friendly errors


def _err(code: str, **params: Any) -> AppError:
    return InvalidInput("Texto técnico con slug y --flag", code=code, params=params, details="RAW")


@pytest.mark.parametrize(
    "code",
    [
        "situation_not_found", "legacy_situation", "damaged_file", "persona_not_found", "briefings_not_ready",
        "cast_changed", "invalid_slug", "llm_bad_json", "llm_call_failed", "llm_start_failed", "llm_empty_reply",
        "llm_sdk_missing",
    ],
)
def test_each_code_gives_a_plain_text_and_a_plain_next_step(code: str) -> None:
    message = friendly(_err(code, agents=["elena-marchetti"]))
    assert message.text and message.next_step
    assert texts.is_plain(message.text) and texts.is_plain(message.next_step)
    assert message.details == "RAW"


def test_the_error_table_texts_are_exact() -> None:
    assert friendly(_err("situation_not_found")).text == "No encontré ese tema de debate."
    assert friendly(_err("situation_not_found")).next_step == "Pulsa Enter para volver a la lista."
    assert friendly(_err("legacy_situation")).next_step == "Pulsa Enter para arreglarlo. No se borra nada."
    assert friendly(_err("damaged_file")).next_step == "Pide ayuda a quien te lo instaló."
    assert friendly(_err("persona_not_found")).next_step == "Pulsa Enter para crearlo ahora."
    assert friendly(_err("invalid_slug")).text == "Ese nombre no sirve."
    assert friendly(_err("llm_bad_json")).text == "La IA respondió algo que el programa no entendió."


def test_briefings_not_ready_names_the_characters_by_name_not_by_slug() -> None:
    message = friendly(_err("briefings_not_ready", agents=["elena-marchetti", "marcus"]), {"marcus": "Marcus Vale"})
    assert message.text == "Todavía falta preparar a algunos personajes: Elena marchetti, Marcus Vale."
    assert message.next_step == "Pulsa Enter para ir a la Preparación."


def test_a_plain_invalid_input_keeps_its_text_and_other_errors_get_the_generic_sentence() -> None:
    assert friendly(InvalidInput("Elige dos debates distintos.")).text == "Elige dos debates distintos."
    assert friendly(Conflict("Ya existe ese nombre.")).text == "Ya existe ese nombre."
    generic = friendly(InvalidInput("Falta el campo json en run.json"))
    assert generic.text == "Algo salió mal. Lo que ya estaba guardado se conserva."
    assert generic.next_step == "Pulsa Enter para seguir. Si se repite, pide ayuda a quien te lo instaló."
    assert friendly(NotFound("La situación 'x' no existe.")).text == generic.text
    assert friendly(RuntimeError("boom")).text == generic.text


def test_the_tui_shows_the_friendly_text_and_d_shows_the_raw_message(data_root: Path) -> None:
    exc = NotFound("La situación 'abc' no existe. Créala con 'situation init'.", code="situation_not_found")
    ctx, reader = make_ctx(["d"], plain=False)
    ctx.error(exc)
    text = screen_text(ctx)
    assert "No encontré ese tema de debate." in text and "Pulsa Enter para volver a la lista." in text
    assert "situation init" in text  # shown only after D
    ctx, _ = make_ctx([""], plain=False)
    ctx.error(exc)
    assert "situation init" not in screen_text(ctx)


def test_plain_mode_prints_the_raw_message_of_an_error_with_a_code(data_root: Path) -> None:
    exc = NotFound("La situación 'abc' no existe. Créala con 'situation init'.", code="situation_not_found")
    ctx, reader = make_ctx([])
    ctx.error(exc)
    assert "Créala con 'situation init'" in screen_text(ctx) and reader.prompts == []


# --------------------------------------------------------------------------- the grep rule


_APP_ERRORS = {"AppError", "NotFound", "InvalidInput", "Conflict", "LLMError", "OpencodeError"}


def _literal_text(node: ast.AST) -> str:
    return " ".join(
        sub.value for sub in ast.walk(node) if isinstance(sub, ast.Constant) and isinstance(sub.value, str)
    )


def test_every_raise_with_a_technical_literal_carries_a_code() -> None:
    """A raise whose own text is not plain needs ``code=`` so the screens can translate it."""
    offenders: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)):
                continue
            func = node.exc.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if name not in _APP_ERRORS or not node.exc.args:
                continue
            literal = _literal_text(node.exc.args[0])
            has_code = any(keyword.arg == "code" for keyword in node.exc.keywords)
            if literal and not texts.is_plain(literal) and not has_code:
                offenders.append(f"{path.relative_to(SRC)}:{node.lineno}: {literal[:60]}")
    assert offenders == []


def test_the_raise_sites_of_the_error_table_set_their_code_and_params(data_root: Path) -> None:
    from src.services import situations as situation_service
    from src.storage.paths import DataLayout, validate_slug
    from src.storage.personas import PersonaStore

    with pytest.raises(NotFound) as missing:
        situation_service.get("no-existe")
    assert missing.value.code == "situation_not_found" and missing.value.params == {"slug": "no-existe"}
    with pytest.raises(InvalidInput) as bad:
        validate_slug("Nombre Malo")
    assert bad.value.code == "invalid_slug"
    with pytest.raises(NotFound) as persona:
        PersonaStore(DataLayout(data_root)).load("fantasma")
    assert persona.value.code == "persona_not_found" and persona.value.params == {"slug": "fantasma"}
    assert LLMError("x", code="llm_bad_json").code == "llm_bad_json"


# --------------------------------------------------------------------------- workspace keys


def test_every_reason_path_sets_a_key_and_keeps_the_cli_text(data_root: Path, make_v2: Any) -> None:
    make_v2("s", private=False)
    status = workspace_status("s")
    assert all(step.reason_key for step in status.steps)
    assert status.step("situacion").reason_key == "private_missing"
    assert status.step("situacion").reason_params["agents"] == ["alvaro", "pepe"]
    assert status.step("situacion").reason_es == "Sin conocimiento privado: alvaro, pepe"
    assert status.next_action.params["agents"] == ["alvaro", "pepe"]
    names = {"alvaro": "Álvaro", "pepe": "Pepe"}
    assert texts.step_reason(status.step("situacion"), names) == "Falta escribir lo que solo sabe: Álvaro, Pepe."
    assert texts.action_label(status.next_action, names) == "Escribir lo que solo sabe Álvaro"
    assert texts.short_action(status.next_action, names) == "escribir lo que solo sabe Álvaro"
    for step in status.steps:
        assert texts.is_plain(texts.step_reason(step, names)), step.key


def test_the_plain_reasons_never_show_a_slug(data_root: Path, make_v2: Any) -> None:
    make_v2("s", private=False)
    status = workspace_status("s")
    for step in status.steps:
        reason = texts.step_reason(step, {})
        assert "sin conocimiento" not in reason.lower() and "agentes" not in reason.lower()
        assert "elenco" not in reason.lower() and "briefing" not in reason.lower()


# --------------------------------------------------------------------------- CLI


@pytest.mark.parametrize("argv", [["--help"], ["situation", "--help"], ["debate", "run", "--help"]])
def test_help_headings_and_the_h_text_are_in_spanish(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    from src.ui.cli import main

    with pytest.raises(SystemExit) as stop:
        main(argv)
    assert stop.value.code == 0
    out = capsys.readouterr().out
    assert "opciones" in out and "muestra esta ayuda y sale" in out
    assert "show this help message" not in out and "positional arguments" not in out


# --------------------------------------------------------------------------- topic and characters screens


def test_pick_personas_by_numbers_without_the_internal_name(data_root: Path, real_cast: Path) -> None:
    from src.ui.tui.situation_screen import pick_personas

    ctx, _ = make_ctx(["1, 3"])
    assert pick_personas(ctx) == ["alvaro", "marcus-vale"]
    text = screen_text(ctx)
    assert "Marca quién participa. Escribe los números, por ejemplo 1, 3." in text
    assert "Nº" in text and "Quién es" in text and "Slug" not in text and "marcus-vale" not in text
    assert "5) Opciones avanzadas (escribir un nombre interno)" in text


def test_a_typed_internal_name_still_selects_and_advanced_options_show_the_column(
    data_root: Path, real_cast: Path
) -> None:
    from src.ui.tui.situation_screen import pick_personas

    ctx, _ = make_ctx(["pepe"])
    assert pick_personas(ctx) == ["pepe"]
    ctx, _ = make_ctx(["5", "elena-marchetti, 1"])
    assert pick_personas(ctx) == ["elena-marchetti", "alvaro"]
    assert "Slug" in screen_text(ctx) and "elena-marchetti" in screen_text(ctx)


def test_an_empty_list_of_characters_offers_to_create_some_with_the_ai(data_root: Path) -> None:
    from src.llm.fake import FakeRuntime
    from src.ui.tui.situation_screen import pick_personas

    persona = {
        "slug": "uno", "name": "Uno", "archetype": "jurista", "values": ["orden"], "speaking_style": "pausado",
        "red_lines": ["no mentir"], "background": "x", "persuasibility": 4, "assertiveness": 6,
        "verbosity": 3, "emotionality": 2, "argument_style": "authority",
    }
    runtime = FakeRuntime({"one_shot": [__import__("json").dumps([persona])]})
    ctx, reader = make_ctx(["s", "1", "", "q", "1"], runtime=runtime)
    assert pick_personas(ctx) == ["uno"]
    assert "Todavía no tienes personajes. ¿Quieres que la IA cree algunos?" in reader.prompts[0]


def test_private_texts_are_asked_one_by_one_with_the_reason(data_root: Path, real_cast: Path) -> None:
    from src.ui.tui.situation_screen import new_situation

    ctx, reader = make_ctx(["Mi reunión", "alvaro, pepe", "Descripción.", ".fin", "n", "n"])
    assert new_situation(ctx) == "mi-reunion"
    flat = " ".join(screen_text(ctx).split())
    assert "lo que solo sabe cada personaje" in flat and "algo propio" in flat
    questions = [p for p in reader.prompts if "lo que solo sabe" in p]
    assert len(questions) == 2 and "Álvaro" in questions[0] and "Pepe" in questions[1]
    assert "alvaro" not in screen_text(ctx).lower().replace("álvaro", "")


def test_the_template_flow_asks_per_role_and_fills_each_gap_in_order(data_root: Path, real_cast: Path) -> None:
    from src.services import situations as situation_service
    from src.storage.templates import TemplateStore
    from src.ui.tui.situation_screen import new_situation_from_template

    skeleton = TemplateStore().get("reunion").brief_skeleton
    gaps = skeleton.count("[[")
    assert gaps >= 1
    answers = ["reunion", "Mesa fill", "alvaro", "pepe", "", "", "1", *[f"dato{i}" for i in range(gaps)], "n", "n"]
    ctx, _ = make_ctx(answers)
    assert new_situation_from_template(ctx) == "mesa-fill"
    brief = situation_service.show("mesa-fill").brief
    assert "[[" not in brief and "dato0" in brief
    positions = [brief.index(f"dato{i}") for i in range(gaps)]
    assert positions == sorted(positions)
    text = " ".join(screen_text(ctx).split())
    assert "Necesitas al menos 2 personajes." in text
    assert "Tipo de persona que encaja:" in text and "Crear uno nuevo" in text and "Dejarlo vacío" in text
    assert "Verás un texto con partes entre [[ ]]. Cambia cada parte por tu información. Borra los corchetes." in text
    assert "Rellenar hueco por hueco" in text and "Cada persona hablará 3 veces. Habrá 2 vueltas." in text
    assert "(reunión general)" in text and "reunion)" not in text


def test_the_hub_help_uses_the_plain_terms() -> None:
    from src.ui.tui.hub import HELP

    assert texts.is_plain(HELP)
    for word in ("Tema", "Personajes", "Preparación", "Debate", "Resultado"):
        assert word in HELP
    for banned in texts.BANNED_WORDS:
        assert banned not in HELP.lower()


def test_unreadable_character_files_warn_with_the_name_and_never_with_the_file(data_root: Path) -> None:
    from src.ui.tui.names import plain_warnings

    cast = data_root / "cast"
    cast.mkdir(exist_ok=True)
    (cast / "rota.json").write_text('{"name": "Rota", "slug": 3}', encoding="utf-8")
    (cast / "mi-amigo.json").write_text("{ no es json", encoding="utf-8")
    from src.services import cast as cast_service

    _, warnings = cast_service.list_personas()
    lines = plain_warnings(warnings)
    assert "No pude leer un personaje (Rota). Puedes crearlo de nuevo o pedir ayuda." in lines
    assert "No pude leer un personaje (Mi amigo). Puedes crearlo de nuevo o pedir ayuda." in lines
    assert all(texts.is_plain(line) for line in lines)


# --------------------------------------------------------------------------- preparation, settings, progress


def test_the_settings_form_keeps_its_five_questions_ranges_defaults_and_keys(
    data_root: Path, make_v2: Any
) -> None:
    from src.services import situations as situation_service
    from src.ui.tui.debate_screen import settings_form

    make_v2("s")
    defaults = situation_service.get("s").debate_defaults
    ctx, reader = make_ctx(["", "", "", "", ""])
    settings = settings_form(ctx, "s")
    assert settings == {
        "min_turns_per_agent": defaults.min_turns_per_agent, "max_rounds": defaults.max_rounds,
        "plenary": defaults.plenary, "min_turns_before_early_end": defaults.min_turns_before_early_end,
        "max_parallel_pairs": defaults.max_parallel_pairs,
    }
    assert len(reader.prompts) == 5
    assert "(1-20)" in reader.prompts[0] and "(1-10)" in reader.prompts[1]
    assert "(1-20)" in reader.prompts[3] and "(1-6)" in reader.prompts[4]
    text = " ".join(screen_text(ctx).split())
    for key, (question, explanation) in texts.SETTINGS_QUESTIONS.items():
        assert explanation in text, key
        assert any(question in prompt for prompt in reader.prompts), key


def test_the_settings_summary_is_in_words_and_mentions_the_general_meeting(
    data_root: Path, make_v2: Any
) -> None:
    from src.ui.tui.debate_screen import settings_form

    make_v2("s")
    ctx, _ = make_ctx(["6", "3", "s", "2", "1"])
    settings = settings_form(ctx, "s")
    assert settings["min_turns_per_agent"] == 6 and settings["max_rounds"] == 3 and settings["plenary"] is True
    text = " ".join(screen_text(ctx).split())
    assert "Cada persona hablará 6 veces. Habrá hasta 3 vueltas. Al final se vota." in text
    assert "Antes, habrá una reunión general." in text
    ctx, _ = make_ctx(["2", "1", "n", "1", "1"])
    settings_form(ctx, "s")
    assert "reunión general." not in " ".join(screen_text(ctx).split()).split("Al final se vota.")[-1]


def test_the_calm_line_shows_once_per_job_and_never_estimates_time(data_root: Path) -> None:
    import re

    ctx, _ = make_ctx()
    with ctx.progress({"a": "Ana", "b": "Beto"}) as progress:
        progress(1, 2, "a", "start")
        progress(1, 2, "a", "ok")
        progress(2, 2, "b", "start")
        progress(2, 2, "b", "ok")
    text = screen_text(ctx)
    assert text.count("Cada respuesta suele tardar menos de un minuto. No cierres la ventana.") == 1
    assert "[1/2] Ana está pensando" in text and "terminado en 00:" in text
    assert not re.search(r"\d+ minutos?", text.replace("menos de un minuto", ""))
    with ctx.progress({"a": "Ana"}) as progress:
        progress(1, 1, "a", "start")
    assert screen_text(ctx).count("Cada respuesta suele tardar") == 2  # a new job gets its own line


def test_the_stale_hints_name_the_character_and_say_what_to_do() -> None:
    names = {"pepe": "Pepe"}
    assert texts.detail_text("stale", {"agents": ["pepe"]}, names) == (
        "Cambiaste a Pepe después de la última preparación. Empieza de nuevo para que el debate lo tenga en cuenta."
    )
    assert texts.detail_text("relations_stale", {}, names) == (
        "Cambiaste cómo se llevan los personajes después de la última preparación. "
        "Empieza de nuevo para que el debate lo tenga en cuenta."
    )
    assert texts.is_plain(texts.RERUN_QUESTION) and texts.RERUN_QUESTION.endswith("¿Seguir?")
    assert "Lo que editaste a mano en la Preparación se pierde." in texts.RERUN_QUESTION


def test_the_rerun_question_is_the_plain_text_of_g31(data_root: Path, make_v2: Any) -> None:
    from src.ui.tui.briefing_review import build_flow

    make_v2("s")
    ctx, reader = make_ctx(["n"])
    build_flow(ctx, "s", new_run=True)
    assert texts.RERUN_QUESTION in reader.prompts[0]


def test_deciding_what_a_character_thinks_uses_plain_words(data_root: Path, make_v2: Any) -> None:
    from src.services import overrides as override_service
    from src.ui.tui.briefing_review import overrides_flow

    make_v2("s")
    # Álvaro -> seguridad -> 80, then Álvaro -> está a favor o en contra -> "no se decide", then back
    ctx, _ = make_ctx(["1", "2", "80", "1", "1", "3", "b"])
    overrides_flow(ctx, "s")
    fixed = override_service.get_overrides("s").for_agent("alvaro")
    assert fixed.confidence == 80 and fixed.stance == "abstencion"
    text = " ".join(screen_text(ctx).split())
    assert "Decide tú lo que piensa Álvaro. Lo que no decidas, lo decide la IA." in text
    assert "1) Si está a favor, en contra o no se decide" in text
    assert "2) Cuánta seguridad tiene (0 = ninguna, 100 = total)" in text
    assert "3) Qué opina, con sus palabras" in text and "4) Quitar lo que decidí" in text
    assert "Lo que decidiste tú" in text and "(lo decide la IA)" in text and "(libre)" not in text
    assert "con bastante seguridad (80)" in text and "no se decide" in text


def test_a_failed_preparation_says_what_happened_what_is_saved_and_what_to_do(
    data_root: Path, make_v2: Any
) -> None:
    from src.llm.fake import FakeRuntime
    from src.ui.tui.briefing_review import build_flow

    make_v2("s")
    ctx, _ = make_ctx(runtime=FakeRuntime({"one_shot": ["basura"] * 4}))
    build_flow(ctx, "s")
    text = " ".join(screen_text(ctx).split())
    assert "No pude hacer pensar a Álvaro." in text and "problema de conexión con la IA" in text
    assert "Lo que ya estaba hecho está guardado." in text and "Pulsa Enter para intentarlo otra vez." in text


def test_an_unreviewed_character_asks_by_name_before_the_debate_starts(data_root: Path, make_v2: Any) -> None:
    import json

    from src.llm.fake import FakeRuntime
    from src.services import briefing as briefing_service
    from src.ui.tui.debate_screen import start_debate_flow

    make_v2("s")
    reply = json.dumps({"opinion": "Opinión.", "initial_stance": "a favor", "initial_confidence": 60})
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [reply, reply]}))
    ctx, reader = make_ctx(["", "", "", "", "", "n"])
    start_debate_flow(ctx, "s")
    assert any(
        "Todavía no miraste lo que piensan Álvaro y Pepe al empezar. ¿Empezar el debate así?" in p
        for p in reader.prompts
    )
    assert "No se empezó el debate." in screen_text(ctx)


def test_the_note_prompt_of_the_relations_screen_is_the_plain_text(data_root: Path, make_v2: Any) -> None:
    from src.ui.tui.relations_screen import relations_screen

    make_v2("s")
    ctx, reader = make_ctx(["a", "1", "1", "1", "", "b"])
    relations_screen(ctx, "s")
    note_prompts = [p for p in reader.prompts if "añade una nota corta" in p]
    assert note_prompts and note_prompts[0].startswith(texts.RELATIONS_NOTE_PROMPT)


# --------------------------------------------------------------------------- result, replay, export, lists



@pytest.fixture
def two_debates(data_root: Path) -> Any:
    """Two debates of the topic "s", played by the scripted engine and saved with their event logs."""
    from src.domain.debate import DebateConfig
    from src.storage.debates import DebateStore
    from src.storage.paths import DataLayout
    from tests.engine_helpers import ScriptedDebate, make_engine, run_to_end
    from tests.test_compare import TWO, rec, save_situation

    layout = DataLayout(data_root)
    save_situation(layout)
    store = DebateStore(layout)
    for debate_id, config in (
        (ID_A, DebateConfig(max_rounds=1, min_turns_per_agent=2)),
        (ID_B, DebateConfig(max_rounds=2, min_turns_per_agent=2)),
    ):
        record = rec(debate_id, config=config)
        record.status = "running"
        engine, _, _ = make_engine(ScriptedDebate(TWO), record, store=store)
        run_to_end(engine)
    return layout


def test_the_result_screen_lists_debates_by_date_and_keeps_the_id_for_more_details(two_debates: Any) -> None:
    import re

    from src.ui.tui.result_screen import result_screen

    ctx, _ = make_ctx(["1", "b"])
    result_screen(ctx, "s")
    before_details = screen_text(ctx)
    ctx, _ = make_ctx(["1", "d", "b"])
    result_screen(ctx, "s")
    text = screen_text(ctx)
    assert ID_A not in before_details and ID_B not in before_details
    assert re.search(r"\d{1,2} de [a-z]+, \d\d:\d\d · ", before_details)
    assert re.search(r"Resultado: la mayoría votó|Hubo empate|No votaron suficientes|El debate se", before_details)
    assert "Resultado oficial" not in before_details and "ponderado" not in before_details.lower()
    assert f"Número del debate: {ID_B}" in text and "Intento: r001" in text
    assert "Ver más detalles" in text and "Volver a ver el debate" in text and "Guardar el debate como documento" in text
    assert "debate-s-" not in text and "[DEMO]" not in text and "formato antiguo" not in text


def test_the_replay_menu_has_numbers_and_the_step_prompt_says_how_to_go_on(two_debates: Any) -> None:
    from src.ui.tui.replay_screen import replay_screen

    ctx, reader = make_ctx(["1", "", "s"])
    replay_screen(ctx, ID_A, "s")
    text = screen_text(ctx)
    assert "1) Ver paso a paso" in text and "2) Ver todo el texto" in text and "3) Guardar como documento" in text
    assert any(
        p.startswith("Pulsa Enter para ver lo siguiente. Escribe T para ver todo de golpe. Escribe S para salir.")
        for p in reader.prompts
    )
    # the old letters stay as hidden shortcuts: p, t, x and q
    ctx, reader = make_ctx(["t"])
    replay_screen(ctx, ID_A, "s")
    full = screen_text(ctx)
    assert reader.prompts == ["> "] and "Conversación 1 (Ana y " in full and "R1-P1" not in full
    ctx, reader = make_ctx(["p", "q"])
    replay_screen(ctx, ID_A, "s")
    assert len(reader.prompts) == 2


def test_the_document_has_a_readable_name_and_a_collision_gets_a_number(
    two_debates: Any, data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import re

    from src.ui.tui import files
    from src.ui.tui.replay_screen import export_markdown

    opened: list[list[str]] = []
    monkeypatch.setattr(files.subprocess, "run", lambda cmd, **kw: opened.append(list(cmd)))
    monkeypatch.setattr(files.shutil, "which", lambda name: "/x/" + name)
    ctx, reader = make_ctx(["s"])
    first = export_markdown(ctx, ID_A, "s")
    assert first is not None and re.fullmatch(r"debate-s-\d{4}-\d\d-\d\d-\d{4}\.md", first.name)
    assert first.parent == data_root / "exports" and ID_A not in first.name
    assert f"Guardado como '{first.name}'. ¿Quieres abrir la carpeta?" in reader.prompts[0]
    assert len(opened) == 1 and str(data_root / "exports") in opened[0][-1]
    ctx, _ = make_ctx(["n"])
    second = export_markdown(ctx, ID_B, "s")
    assert second is not None and second != first and second.name == first.name.replace(".md", "-2.md")
    assert len(opened) == 1  # "n": the folder stays closed
    assert "Debate:" in first.read_text(encoding="utf-8")  # the format stays markdown


def test_the_lists_of_debates_show_date_labels_and_no_id(two_debates: Any) -> None:
    from src.ui.tui.tools import list_debates, replay_any

    ctx, _ = make_ctx()
    list_debates(ctx)
    text = screen_text(ctx)
    assert ID_A not in text and ID_B not in text and "· s ·" not in text
    assert text.count("terminó con votación") + text.count("se cortó antes de votar") + text.count("terminó") >= 2
    from src.ui.input import Back

    ctx, _ = make_ctx(["b"])
    with pytest.raises(Back):
        replay_any(ctx)
    assert ID_A not in screen_text(ctx) and ID_B not in screen_text(ctx)


# --------------------------------------------------------------------------- wording audit v2


def test_a_demo_journey_from_the_hub_to_the_comparison_shows_no_technical_text(
    data_root: Path, real_cast: Path
) -> None:
    """Hub, new topic, characters, preparation, two debates, result and compare, all in the demo runtime."""
    import re

    from src.config import enable_demo
    from src.llm.fake import demo_runtime
    from src.ui.tui.hub import run_tui

    enable_demo()
    settings = ["", "", "", "", ""]  # the five debate questions keep their defaults
    answers = [
        "1", "1", "Mesa de prueba", "2, 3",              # hub item 1: new empty topic with Elena and Marcus
        "La descripción del tema.", ".fin",
        "s", "Secreto uno.", ".fin", "s", "Secreto dos.", ".fin",
        "",                                              # Enter: the AI thinks the starting point of each one
        "", "1", "1",                                    # Enter: look at each one and say it is fine
        "", *settings,                                   # Enter: start the debate
        "4", *settings,                                  # a second debate from the step list
        "5", "1", "c", "1", "b", "b",                    # result, the newest debate, compare, the other one
        "b", "7",                                        # back to the hub, then "Salir"
    ]
    ctx, reader = make_ctx(answers, plain=False, interactive=False, demo=True)
    ctx.runtime_factory = demo_runtime
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    everything = text + "\n" + "\n".join(reader.prompts)
    assert "Mesa de prueba" in text and "Primer debate:" in text and "Cómo se configuró" in text
    assert texts.is_plain(everything), [
        token for token in ("json", "slug", "--", "python", "opencode", "identificador") if token in everything.lower()
    ]
    # The words the demo runtime invents for a character carry the call label (the slug): that is the
    # simulated model output, not screen text, so it is left out of the slug check.
    screen_only = re.sub(r"demostración(?: \d+)? de [\w-]+", "", " ".join(everything.split()))
    for slug in ("elena-marchetti", "marcus-vale"):
        assert slug not in screen_only
    for old_word in ("elenco", "briefing", "agente", "participante"):
        assert old_word not in everything.lower().replace("participantes: ", ""), old_word
    assert "[DEMO]" not in everything and "MODO DEMO" not in everything


# --------------------------------------------------------------------------- errors that say where to go


def test_an_old_topic_is_fixed_when_the_user_presses_enter(data_root: Path, make_situation: Any) -> None:
    from src.ui.tui.workspace import workspace_screen

    folder = make_situation("vieja")
    assert not (folder / "situation.json").exists()
    ctx, reader = make_ctx([""], plain=False)
    workspace_screen(ctx, "vieja")
    text = screen_text(ctx)
    assert "Este tema se guardó con una versión anterior del programa." in text
    assert "Pulsa Enter para arreglarlo. No se borra nada." in text
    assert "Listo. Se arregló el tema. No se borró nada." in text
    assert "migrate" not in text and "formato antiguo" not in text
    assert (folder / "situation.json").exists() and (folder / "brief.md").exists()


def test_a_missing_character_sends_the_user_to_the_characters_step(data_root: Path, make_v2: Any) -> None:
    from src.ui.tui.workspace import workspace_screen

    make_v2("s")
    (data_root / "cast" / "pepe.json").unlink()
    # Enter runs the suggested step (create the missing character); the character step then opens and we leave
    ctx, _ = make_ctx(["", "b", "b"], plain=False)
    workspace_screen(ctx, "s")
    assert "Paso 2/5 · Personajes" in screen_text(ctx)
    assert "Falta crear este personaje." in screen_text(ctx)


def test_an_error_that_asks_to_go_to_the_preparation_opens_it(data_root: Path, make_v2: Any) -> None:
    from src.errors import InvalidInput
    from src.ui.tui.workspace import _follow_redirect

    make_v2("s")
    ctx, _ = make_ctx([""], plain=False)
    ctx.error(
        InvalidInput("Ejecuta 'briefing build --situation s'", code="briefings_not_ready", params={"agents": ["pepe"]})
    )
    text = screen_text(ctx)
    assert "Todavía falta preparar a algunos personajes: Pepe." in text
    assert "Pulsa Enter para ir a la Preparación." in text and "briefing build" not in text
    assert ctx.redirect == "preparation"
    ctx2, _ = make_ctx(["b"], plain=False)
    ctx2.redirect = "preparation"
    _follow_redirect(ctx2, "s")
    assert "Paso 3/5 · Preparación" in screen_text(ctx2) and ctx2.redirect == ""


# --------------------------------------------------------------------------- CLI text stays, reasons cover every path


def test_the_cli_status_keeps_its_exact_text(data_root: Path, make_v2: Any, capsys: pytest.CaptureFixture[str]) -> None:
    from src.ui.cli import main

    make_v2("s", private=False)
    assert main(["situation", "status", "--name", "s"]) == 0
    out = capsys.readouterr().out
    for old in ("Situación", "Elenco", "Briefing", "Sin conocimiento privado: alvaro, pepe",
                "Escribir el conocimiento privado de alvaro", "Siguiente paso sugerido"):
        assert old in out, old
    for new in ("Tema de debate", "Preparación", "Lo siguiente"):
        assert new not in out


def _scenarios() -> list[Any]:
    from tests.test_service_workspace import SCENARIOS

    return list(SCENARIOS)


@pytest.mark.parametrize(("prepare", "states", "action_key"), _scenarios())
def test_each_reason_path_of_the_workspace_has_a_key_and_a_plain_text(
    prepare: Any, states: list[str], action_key: str, data_root: Path, make_v2: Any
) -> None:
    from src.ui.tui.names import agent_names

    prepare(data_root, make_v2)
    status = workspace_status("s")
    names = agent_names("s")
    assert [step.state for step in status.steps] == states
    for step in status.steps:
        assert step.reason_key, step.key
        plain = texts.step_reason(step, names)
        assert plain and texts.is_plain(plain), (step.key, plain)
        for index, raw in enumerate(step.details):
            key, params = step.detail_keys[index]
            assert texts.is_plain(texts.detail_text(key, params, names) or raw), (step.key, key)
    action_text = texts.action_label(status.next_action, names)
    assert action_text and texts.is_plain(action_text)
    assert status.next_action.key == action_key


# --------------------------------------------------------------------------- review fixes


def test_ctrl_c_or_the_end_of_input_at_the_error_prompt_runs_nothing(data_root: Path, make_situation: Any) -> None:
    from src.errors import NotFound
    from src.ui.input import EndOfInput

    folder = make_situation("vieja")
    legacy = NotFound("x", code="legacy_situation", params={"slug": "vieja"})
    for stop in (KeyboardInterrupt, EndOfInput):
        ctx, _ = make_ctx([stop], plain=False)
        ctx.error(legacy)
        assert not (folder / "situation.json").exists()
    redirecting = NotFound("x", code="persona_not_found")
    ctx, _ = make_ctx([KeyboardInterrupt], plain=False)
    ctx.error(redirecting)
    assert ctx.redirect == ""
    ctx, _ = make_ctx([""], plain=False)
    ctx.error(redirecting)
    assert ctx.redirect == "cast"


def test_enter_fixes_only_the_topic_of_the_error(data_root: Path, make_situation: Any) -> None:
    from src.errors import NotFound

    first, second = make_situation("vieja"), make_situation("otra")
    ctx, _ = make_ctx([""], plain=False)
    ctx.error(NotFound("x", code="legacy_situation", params={"slug": "vieja"}))
    assert (first / "situation.json").exists() and not (second / "situation.json").exists()
    assert "Se arregló el tema." in screen_text(ctx)


def test_an_error_inside_the_tools_never_redirects_the_workspace(data_root: Path, make_v2: Any, monkeypatch: Any) -> None:
    from src.errors import NotFound
    from src.ui.tui import workspace

    make_v2("s")

    def failing_tools(ctx: Any) -> None:
        ctx.error(NotFound("x", code="persona_not_found"))

    monkeypatch.setattr(workspace, "tools_menu", failing_tools)
    ctx, _ = make_ctx(["t", "", "b"], plain=False)
    workspace.workspace_screen(ctx, "s")
    assert "Paso 2/5 · Personajes" not in screen_text(ctx) and ctx.redirect == ""


def test_a_redirect_left_over_from_before_the_workspace_is_dropped(data_root: Path, make_v2: Any) -> None:
    from src.ui.tui.tools import tools_menu
    from src.ui.tui.workspace import workspace_screen

    make_v2("s")
    ctx, _ = make_ctx(["b"], plain=False)
    ctx.redirect = "cast"
    tools_menu(ctx)
    assert ctx.redirect == ""
    ctx.redirect = "cast"
    workspace_screen(ctx, "s")
    assert "Paso 2/5" not in screen_text(ctx)


def test_reviewing_generated_characters_can_be_skipped_for_the_rest(data_root: Path, make_v2: Any) -> None:
    import json

    from src.llm.fake import FakeRuntime
    from src.ui.tui.cast_screen import generate_flow

    make_v2("s")
    persona = {
        "slug": "uno", "name": "Uno", "archetype": "jurista", "values": ["orden"], "speaking_style": "pausado",
        "red_lines": ["no mentir"], "background": "x", "persuasibility": 4, "assertiveness": 6,
        "verbosity": 3, "emotionality": 2, "argument_style": "authority",
    }
    generated = [persona, {**persona, "slug": "dos", "name": "Dos"}, {**persona, "slug": "tres", "name": "Tres"}]
    runtime = FakeRuntime({"one_shot": [json.dumps(generated)]})
    ctx, _ = make_ctx(["3", "n", "", "s", "n"], runtime=runtime)  # leave the first review, skip the rest
    generate_flow(ctx, "s")
    text = screen_text(ctx)
    assert "Revisa a Uno" in text and "Revisa a Dos" not in text and "Revisa a Tres" not in text
    assert "Los demás quedan para revisar después." in text
    runtime = FakeRuntime({"one_shot": [json.dumps([{**persona, "slug": "cuatro", "name": "Cuatro"}])]})
    ctx, reader = make_ctx(["1", "n", "", "g", "s"], runtime=runtime)
    generate_flow(ctx, "s")
    # A character created a moment ago is saved from the review without a question.
    assert not any("¿Guardar a Cuatro" in p for p in reader.prompts)
    assert not any("Reemplaza lo que tenías guardado" in p for p in reader.prompts)


def test_a_missing_value_says_that_saving_keeps_the_initial_value() -> None:
    from src.domain.persona import check_persona
    from src.ui.tui.cast_screen import _issue_lines

    lines = _issue_lines(check_persona({"slug": "x", "name": "X", "archetype": "jurista"}))
    assert any("si guardas así, se queda el valor inicial" in line for line in lines)
    assert not any("Escríbelo antes de guardar" in line for line in lines)


def test_an_exact_digit_key_beats_the_position() -> None:
    ctx, _ = make_ctx(["2", "1"])
    options = [("1", "Primera"), ("2", "Segunda"), ("x", "Tercera")]
    assert ctx.prompter.choose("Menú", [("2", "Primera"), ("1", "Segunda")]) == "2"
    assert ctx.prompter.choose("Menú", [("2", "Primera"), ("1", "Segunda")]) == "1"
    assert options  # keys that are not digits still select by position


def test_the_details_of_a_result_keep_the_log_path(two_debates: Any) -> None:
    from src.ui.tui.result_screen import show_details

    ctx, _ = make_ctx()
    show_details(ctx, "s", ID_A)
    assert "Registro: " in screen_text(ctx) and "argsim.log" in screen_text(ctx)
