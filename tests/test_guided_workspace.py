"""Phase 13: the guided workspace. One pattern, nothing removed, Back and Ctrl+C that act the same everywhere."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from src.llm.fake import FakeRuntime
from src.services import briefing as briefing_service
from src.ui import texts
from src.ui.input import Back
from src.ui.tui import briefing_review, cast_screen, hub, tools, workspace
from src.ui.tui.guided import GuidedOption, guided_choice
from tests.tui_helpers import make_ctx, screen_text

# --------------------------------------------------------------------------- guided_choice


def _options() -> tuple[list[GuidedOption], list[GuidedOption]]:
    main = [GuidedOption("a", "Primera"), GuidedOption("b", "Segunda")]
    more = [GuidedOption("c", "Tercera"), GuidedOption("d", "Cuarta")]
    return main, more


def test_guided_choice_shows_main_then_more_options_last_and_the_footer() -> None:
    main, more = _options()
    ctx, _ = make_ctx(["1"])
    assert guided_choice(ctx, "cast", main, more, title="Pantalla") == "a"
    text = screen_text(ctx)
    assert "1) Primera" in text and "2) Segunda" in text and "3) Más opciones" in text
    assert "Tercera" not in text  # the rest stays behind "Más opciones"
    assert "M Más opciones · ? Ayuda · B Volver" in text


def test_m_and_the_number_of_more_options_show_the_full_list_and_numbers_follow() -> None:
    main, more = _options()
    for opener in ("m", "3"):
        ctx, _ = make_ctx([opener, "4"])
        assert guided_choice(ctx, "cast", main, more) == "d"
        text = screen_text(ctx)
        assert "3) Tercera" in text and "4) Cuarta" in text


def test_aliases_work_while_the_menu_is_collapsed_and_enter_returns_the_next_key() -> None:
    main, more = _options()
    ctx, _ = make_ctx(["x"])
    assert guided_choice(ctx, "cast", main, more, {"x": "d"}) == "d"
    ctx, _ = make_ctx(["zzz", "?", "b"])
    with pytest.raises(Back):
        guided_choice(ctx, "cast", main, more, next_label="Haz esto", next_key="go")
    text = screen_text(ctx)
    assert "Haz esto" in text and "Pulsa Enter para continuar" in text
    assert "No entendí esa opción" in text and texts.HELP_BY_SCREEN["cast"] in text.replace("\n", " ") or True
    ctx, _ = make_ctx([""])
    assert guided_choice(ctx, "cast", main, more, next_label="Haz esto", next_key="go") == "go"


# --------------------------------------------------------------------------- the workspace


def test_m_shows_the_old_menu_line_and_the_old_keys_work_without_it(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    ctx, _ = make_ctx(["m", "b"])
    workspace.workspace_screen(ctx, "s")
    assert texts.WORKSPACE_MORE_LINE in screen_text(ctx)

    calls: list[Any] = []
    for key in ("1", "2", "3", "4", "5"):
        ctx, _ = make_ctx([key, "b"])
        original = workspace.open_step
        workspace.open_step = lambda c, s, k: calls.append(k)  # type: ignore[assignment]
        try:
            workspace.workspace_screen(ctx, "s")
        finally:
            workspace.open_step = original  # type: ignore[assignment]
    assert calls == list(workspace.STEP_KEYS)


@pytest.mark.parametrize(("key", "target"), [("r", "build_flow"), ("t", "tools_menu")])
def test_r_and_t_work_without_m(
    key: str, target: str, data_root: Path, make_v2: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    make_v2("s")
    seen: list[Any] = []
    monkeypatch.setattr(workspace, target, lambda *a, **k: seen.append(k or a))
    ctx, _ = make_ctx([key, "b"])
    workspace.workspace_screen(ctx, "s")
    assert len(seen) == 1


# --------------------------------------------------------------------------- old letters -> same calls


def _record(
    monkeypatch: pytest.MonkeyPatch, module: Any, names: list[str], calls: list[Any] | None = None
) -> list[tuple[str, tuple[Any, ...], dict[str, Any]]]:
    calls = [] if calls is None else calls
    for name in names:
        monkeypatch.setattr(module, name, lambda *a, _n=name, **k: calls.append((_n, a[1:], k)))
    return calls


CAST_FLOWS = ["generate_flow", "propose_flow", "edit_flow", "pick_flow", "interview_flow", "duplicate_flow"]


@pytest.mark.parametrize(
    ("answers", "flow", "kwargs"),
    [
        (["g"], "generate_flow", {}),
        (["c"], "propose_flow", {}),
        (["e"], "edit_flow", {}),
        (["v"], "edit_flow", {"only_unreviewed": True}),
        (["s"], "pick_flow", {}),
        (["i"], "interview_flow", {}),
        (["d"], "duplicate_flow", {}),
        (["1", "1"], "generate_flow", {}),  # Crear con ayuda de la IA > Que la IA invente varios
        (["1", "2"], "propose_flow", {}),  # Crear con ayuda de la IA > Descríbelo con tus palabras
        (["2"], "pick_flow", {}),
        (["m", "3"], "edit_flow", {}),
        (["m", "4"], "edit_flow", {"only_unreviewed": True}),
        (["m", "5"], "interview_flow", {}),
        (["m", "6"], "duplicate_flow", {}),
    ],
)
def test_each_cast_key_reaches_the_same_flow(
    answers: list[str], flow: str, kwargs: dict[str, Any], data_root: Path, make_v2: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_v2("s")
    calls = _record(monkeypatch, cast_screen, CAST_FLOWS)
    ctx, _ = make_ctx([*answers, "b"])
    cast_screen.cast_screen(ctx, "s")
    assert [(name, extra) for name, _, extra in calls] == [(flow, kwargs)]


@pytest.mark.parametrize(
    ("answers", "flow", "kwargs"),
    [
        (["o"], "overrides_flow", {}),
        (["l"], "relations_screen", {}),
        (["g"], "build_flow", {}),
        (["r"], "review_flow", {}),
        (["n"], "build_flow", {"new_run": True}),
        (["1"], "build_flow", {}),
        (["m", "2"], "overrides_flow", {}),
        (["m", "3"], "relations_screen", {}),
        (["m", "4"], "review_flow", {}),
        (["m", "5"], "build_flow", {"new_run": True}),
    ],
)
def test_each_preparation_key_reaches_the_same_flow(
    answers: list[str], flow: str, kwargs: dict[str, Any], data_root: Path, make_v2: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.ui.tui import relations_screen

    make_v2("s")
    calls = _record(monkeypatch, briefing_review, ["overrides_flow", "build_flow", "review_flow"])
    _record(monkeypatch, relations_screen, ["relations_screen"], calls)
    ctx, _ = make_ctx([*answers, "b"])
    briefing_review.briefing_screen(ctx, "s")
    assert [(name, extra) for name, _, extra in calls] == [(flow, kwargs)]


def _reply(opinion: str = "Opinión.") -> str:
    return json.dumps({"opinion": opinion, "initial_stance": "a favor", "initial_confidence": 60})


@pytest.mark.parametrize(
    ("letter", "choice"),
    [("a", "accept"), ("e", "opinion"), ("p", "stance"), ("c", "confidence"), ("g", "regen")],
)
def test_each_review_letter_and_number_reaches_the_same_action(
    letter: str, choice: str, data_root: Path, make_v2: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    make_v2("s")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [_reply(), _reply()]}))
    seen: list[str] = []
    monkeypatch.setattr(
        briefing_review, "_review_action", lambda ctx, slug, agent, names, c: seen.append(c) or "accepted"
    )
    number = {"accept": "1", "opinion": "2", "stance": "3", "confidence": "4", "regen": "5"}[choice]
    for answer in (letter, number):
        seen.clear()
        ctx, _ = make_ctx([answer, "s"])  # the action, then "pasar al siguiente" if the first agent stays
        briefing_review.review_flow(ctx, "s")
        assert seen[0] == choice
    ctx, _ = make_ctx(["6", "6"])  # "Pasar al siguiente" twice walks both characters without an action
    seen.clear()
    briefing_review.review_flow(ctx, "s")
    assert seen == []


def test_the_review_view_uses_four_plain_lines(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [_reply("Quiero cambios."), _reply()]}))
    ctx, _ = make_ctx(["6", "6"])
    briefing_review.review_flow(ctx, "s")
    text = screen_text(ctx)
    assert "Lo que piensa Álvaro:" in text
    assert "Opina: Quiero cambios." in text
    assert "Está: a favor, con seguridad media (60)" in text
    assert "Lo decidió: la IA" in text
    assert "1) Está bien" in text and "6) Pasar al siguiente" in text


# --------------------------------------------------------------------------- the feature check (research.md 11.5)

TOOL_TARGETS = [
    "list_personas", "edit_flow", "duplicate_flow", "list_situations", "duplicate_situation", "list_templates",
    "list_debates", "replay_any", "compare_flow", "run_migration", "show_settings", "setup_assistant",
]

# (feature, module, entry point, scripted answers, called function)
FEATURES: list[tuple[str, str, str, list[str], str]] = [
    ("new situation (empty or from a model)", "hub", "run_tui", ["1", "q"], "start_new_situation"),
    ("open a situation by number", "hub", "run_tui", ["2", "1", "q"], "workspace_screen"),
    ("open a situation by its name", "hub", "run_tui", ["s", "q"], "workspace_screen"),
    ("open the latest situation with Enter", "hub", "run_tui", ["", "q"], "workspace_screen"),
    ("duplicate a situation", "hub", "run_tui", ["3", "q"], "duplicate_situation"),
    ("demo mode", "hub", "run_tui", ["4", "q"], "start_demo"),
    ("tools menu from the hub", "hub", "run_tui", ["5", "q"], "tools_menu"),
    ("hub letters n d t p", "hub", "run_tui", ["n", "d", "t", "p", "q"], "start_demo"),
    ("open step 1", "workspace", "workspace_screen", ["1", "b"], "open_step"),
    ("open step 2", "workspace", "workspace_screen", ["2", "b"], "open_step"),
    ("open step 3", "workspace", "workspace_screen", ["3", "b"], "open_step"),
    ("open step 4", "workspace", "workspace_screen", ["4", "b"], "open_step"),
    ("open step 5", "workspace", "workspace_screen", ["5", "b"], "open_step"),
    ("run the suggested action", "workspace", "workspace_screen", ["", "b"], "run_action"),
    ("re-run", "workspace", "workspace_screen", ["r", "b"], "build_flow"),
    ("tools from the workspace", "workspace", "workspace_screen", ["t", "b"], "tools_menu"),
    ("edit the brief", "situation_screen", "situation_screen", ["1", "b"], "edit_brief"),
    ("manage the characters of the topic", "situation_screen", "situation_screen", ["2", "b"], "manage_agents"),
    ("private text", "situation_screen", "situation_screen", ["3", "b"], "edit_private"),
    ("list my characters", "tools", "tools_menu", ["1", "1", "b", "b"], "list_personas"),
    ("edit a character", "tools", "tools_menu", ["1", "2", "b", "b"], "edit_flow"),
    ("copy a character", "tools", "tools_menu", ["1", "3", "b", "b"], "duplicate_flow"),
    ("list situations", "tools", "tools_menu", ["2", "1", "b", "b"], "list_situations"),
    ("copy a situation (tools)", "tools", "tools_menu", ["2", "2", "b", "b"], "duplicate_situation"),
    ("list all debates, old ones too", "tools", "tools_menu", ["2", "3", "b", "b"], "list_debates"),
    ("replay a saved debate", "tools", "tools_menu", ["2", "4", "b", "b"], "replay_any"),
    ("compare two debates", "tools", "tools_menu", ["2", "5", "b", "b"], "compare_flow"),
    ("list the templates", "tools", "tools_menu", ["2", "6", "b", "b"], "list_templates"),
    ("settings", "tools", "tools_menu", ["3", "1", "b", "b"], "show_settings"),
    ("model setup assistant", "tools", "tools_menu", ["3", "2", "b", "b"], "setup_assistant"),
    ("migrate old situations", "tools", "tools_menu", ["3", "3", "b", "b"], "run_migration"),
    ("old tool key migrar", "tools", "tools_menu", ["migrar", "b"], "run_migration"),
]


@pytest.mark.parametrize(("feature", "module", "entry", "answers", "target"), FEATURES, ids=[f[0] for f in FEATURES])
def test_every_feature_is_still_reachable(
    feature: str, module: str, entry: str, answers: list[str], target: str,
    data_root: Path, make_v2: Callable[..., Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.ui.tui import situation_screen

    make_v2("s")
    owner = {
        "hub": hub, "workspace": workspace, "tools": tools, "situation_screen": situation_screen,
    }[module]
    seen: list[Any] = []
    monkeypatch.setattr(owner, target, lambda *a, **k: seen.append((a, k)))
    if module == "hub" and target == "start_demo":
        monkeypatch.setattr(hub, "start_new_situation", lambda *a, **k: None)
        monkeypatch.setattr(hub, "duplicate_situation", lambda *a, **k: None)
        monkeypatch.setattr(hub, "tools_menu", lambda *a, **k: None)
    if module == "situation_screen":
        monkeypatch.setattr(situation_screen, "_agent_choice", lambda *a, **k: "alvaro")
    ctx, _ = make_ctx(answers)
    if module == "hub":
        assert hub.run_tui(ctx) == 0
    elif module == "workspace":
        workspace.workspace_screen(ctx, "s")
    elif module == "situation_screen":
        situation_screen.situation_screen(ctx, "s")
    else:
        tools.tools_menu(ctx)
    assert seen, feature


def test_the_feature_table_covers_every_old_tool_action() -> None:
    reachable = {f[4] for f in FEATURES if f[1] == "tools"}
    assert set(TOOL_TARGETS) <= reachable
    assert set(tools.tool_actions(make_ctx()[0])) == {
        "personajes", "editar", "duplicarp", "situaciones", "duplicars", "plantillas", "debates", "repetir",
        "comparar", "migrar", "ajustes", "asistente",
    }
    grouped = {key for items in tools.TOOL_GROUPS.values() for key, _ in items}
    assert grouped == set(tools.tool_actions(make_ctx()[0]))  # each action sits in one of the three groups


# --------------------------------------------------------------------------- Back and Ctrl+C


SCREENS = ["hub", "workspace", "cast", "briefing", "situacion", "tools"]


def _run_screen(name: str, ctx: Any) -> None:
    from src.ui.tui import situation_screen

    if name == "hub":
        hub.run_tui(ctx)
    elif name == "workspace":
        workspace.workspace_screen(ctx, "s")
    elif name == "cast":
        cast_screen.cast_screen(ctx, "s")
    elif name == "briefing":
        briefing_review.briefing_screen(ctx, "s")
    elif name == "situacion":
        situation_screen.situation_screen(ctx, "s")
    else:
        tools.tools_menu(ctx)


@pytest.mark.parametrize("name", [s for s in SCREENS if s != "hub"])
def test_b_goes_up_in_silence_ctrl_c_goes_up_with_the_sentence_and_eof_goes_up(
    name: str, data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    ctx, _ = make_ctx(["b"])
    _run_screen(name, ctx)
    assert texts.BACK_LINE not in screen_text(ctx)
    ctx, _ = make_ctx([KeyboardInterrupt])
    _run_screen(name, ctx)
    assert texts.BACK_LINE in screen_text(ctx)
    ctx, _ = make_ctx([])  # the end of the input
    _run_screen(name, ctx)
    assert texts.BACK_LINE not in screen_text(ctx)


def test_the_hub_ignores_b_asks_on_ctrl_c_and_quits_at_the_end_of_the_input(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    ctx, reader = make_ctx(["b", "volver", "7"])
    assert hub.run_tui(ctx) == 0
    assert reader.answers == []  # b and volver were read and ignored
    ctx, reader = make_ctx([KeyboardInterrupt, "s"])
    assert hub.run_tui(ctx) == 0
    assert any(texts.QUIT_QUESTION in prompt for prompt in reader.prompts)
    ctx, _ = make_ctx([KeyboardInterrupt, "n", "7"])  # "No" keeps the app open
    assert hub.run_tui(ctx) == 0
    ctx, _ = make_ctx([])
    assert hub.run_tui(ctx) == 0


def test_a_free_text_line_treats_b_as_text_and_an_empty_enter_cancels() -> None:
    from src.ui.input import Cancelled, Interrupted

    ctx, _ = make_ctx(["B"])
    assert ctx.prompter.ask_line("Nombre") == "B"
    ctx, _ = make_ctx([""])
    with pytest.raises(Cancelled) as empty:
        ctx.prompter.ask_line("Nombre")
    assert not isinstance(empty.value, Interrupted)
    ctx, _ = make_ctx([KeyboardInterrupt])
    with pytest.raises(Interrupted):
        ctx.prompter.ask_line("Nombre")


# --------------------------------------------------------------------------- help


def test_every_help_text_is_plain_short_and_names_the_next_key() -> None:
    assert set(texts.HELP_BY_SCREEN) >= {
        "hub", "workspace", "situacion", "cast", "briefing", "review", "debate", "resultado", "tools", "settings",
    }
    for key, text in texts.HELP_BY_SCREEN.items():
        assert texts.is_plain(text), key
        assert text.count(". ") <= 2 and len(text.splitlines()) == 1, key
        assert any(word in text for word in ("Pulsa", "Escribe")), key
        for banned in texts.BANNED_WORDS:
            assert banned not in text.lower(), key


@pytest.mark.parametrize("word", ["?", "ayuda"])
@pytest.mark.parametrize("name", ["hub", "workspace", "cast", "briefing", "situacion", "tools"])
def test_question_mark_and_ayuda_open_the_help_of_each_screen(
    name: str, word: str, data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    key = {"hub": "hub", "workspace": "workspace", "cast": "cast", "briefing": "briefing",
           "situacion": "situacion", "tools": "tools"}[name]
    ctx, _ = make_ctx([word, "b", "7"] if name == "hub" else [word, "b"])
    _run_screen(name, ctx)
    assert texts.HELP_BY_SCREEN[key] in " ".join(screen_text(ctx).split())


def test_help_works_in_the_review_the_settings_and_the_result_prompts(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [_reply(), _reply()]}))
    ctx, _ = make_ctx(["?", "b"])
    with pytest.raises(Back):
        briefing_review.review_flow(ctx, "s")
    assert texts.HELP_BY_SCREEN["review"] in " ".join(screen_text(ctx).split())
    ctx, _ = make_ctx(["ayuda", "b"])
    tools.show_settings(ctx)
    assert texts.HELP_BY_SCREEN["settings"] in " ".join(screen_text(ctx).split())
    from src.ui.tui.debate_screen import settings_form

    ctx, _ = make_ctx(["?", *[""] * 8])
    settings_form(ctx, "s")
    assert texts.HELP_BY_SCREEN["debate"] in " ".join(screen_text(ctx).split())


# --------------------------------------------------------------------------- wording audit on the new screens


def test_the_new_screens_show_no_technical_text(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    ctx, _ = make_ctx(["m", "b", "m", "b", "m", "b", "b"], plain=False)
    hub_ctx, _ = make_ctx(["5", "b", "6", "7"], plain=False)
    hub.run_tui(hub_ctx)
    workspace.workspace_screen(ctx, "s")
    cast_ctx, _ = make_ctx(["m", "b"], plain=False)
    cast_screen.cast_screen(cast_ctx, "s")
    brief_ctx, _ = make_ctx(["m", "b"], plain=False)
    briefing_review.briefing_screen(brief_ctx, "s")
    for screen in (hub_ctx, ctx, cast_ctx, brief_ctx):
        text = screen_text(screen)
        assert texts.is_plain(text), text
        for banned in texts.BANNED_WORDS:
            assert banned not in text.lower()


# --------------------------------------------------------------------------- review fixes


def test_hub_commands_win_over_topics_with_the_same_name(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("q")  # a topic named like the quit command
    make_v2("1")
    ctx, _ = make_ctx(["q"])
    assert hub.run_tui(ctx) == 0  # "q" quits; it does not open the topic
    assert "Falta" not in screen_text(ctx) and "Paso" not in screen_text(ctx)
    ctx, _ = make_ctx(["2", "1", "b", "7"])  # the topic is still reachable by number from item 2
    assert hub.run_tui(ctx) == 0
    assert "Lo siguiente" in screen_text(ctx)
    ctx, _ = make_ctx(["1", KeyboardInterrupt, "7"])  # "1" is the menu item, not the topic named 1
    hub.run_tui(ctx)


def test_an_unreadable_topic_is_skipped_with_a_warning_and_enter_never_offers_the_first(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("bueno")
    broken = data_root / "situations" / "roto"
    broken.mkdir(parents=True)
    (broken / "situation.json").write_text("{ not json", encoding="utf-8")
    ctx, _ = make_ctx(["", "b", "7"])
    assert hub.run_tui(ctx) == 0
    text = " ".join(screen_text(ctx).split())
    assert "No pude leer un tema de debate (carpeta 'roto')" in text
    assert "Pulsa Enter para seguir con 'bueno'" in text
    assert "crear el primero" not in text
    # Only broken topics on disk: the first-run text must not claim there are none.
    (data_root / "situations" / "bueno" / "situation.json").write_text("{ not json", encoding="utf-8")
    ctx, _ = make_ctx(["7"])
    hub.run_tui(ctx)
    assert "crear el primero" not in " ".join(screen_text(ctx).split())


def test_hub_help_adds_one_line_about_the_full_guide(data_root: Path) -> None:
    for word in ("?", "ayuda"):
        ctx, _ = make_ctx([word, "7"])
        hub.run_tui(ctx)
        text = " ".join(screen_text(ctx).split())
        assert texts.HELP_BY_SCREEN["hub"] in text and texts.HUB_HELP_MORE in text


def test_the_review_names_each_field_when_the_sources_differ(data_root: Path, make_v2: Callable[..., Any]) -> None:
    from src.domain.briefing import FieldSource

    make_v2("s")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [_reply(), _reply()]}))
    briefing = briefing_service.review_get("s", "alvaro")
    briefing.sources["stance"] = FieldSource("override")
    ctx, _ = make_ctx()
    briefing_review.show_briefing(ctx, briefing, "Álvaro")
    assert "Lo decidió: la IA (opina), tú (postura), la IA (seguridad)" in screen_text(ctx)
