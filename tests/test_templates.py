"""Phase 9: built-in situation templates (package data, creation, gap check, TUI, CLI)."""

from __future__ import annotations

import json
from collections.abc import Callable
from importlib import resources
from pathlib import Path
from typing import Any

import pytest

from src.domain.debate import DebateConfig
from src.domain.template import GAP_MARKER, SituationTemplate
from src.errors import Conflict, InvalidInput, NotFound
from src.main import main
from src.services import situations as situation_service
from src.services import templates as template_service
from src.services.workspace import workspace_status
from src.storage.paths import DataLayout, validate_slug
from src.storage.situations import SituationStore
from src.storage.templates import TemplateStore
from src.ui import texts
from src.ui.tui.hub import run_tui
from src.ui.tui.situation_screen import new_situation, situation_screen
from src.ui.tui.tools import tools_menu
from src.ui.tui.workspace import workspace_screen
from tests.test_cli_phase1 import feed_input
from tests.tui_helpers import make_ctx, screen_text

SLUGS = ["juicio", "negociacion", "reunion"]
EXPECTED = {
    "reunion": (3, 2, True, 1),
    "negociacion": (5, 3, False, 1),
    "juicio": (4, 2, True, 2),
}


def test_each_builtin_template_validates() -> None:
    templates, warnings = TemplateStore().list_templates()
    assert warnings == []
    assert [t.slug for t in templates] == SLUGS
    for template in templates:
        validate_slug(template.slug)
        assert 2 <= len(template.roles) <= 12
        assert GAP_MARKER in template.brief_skeleton
        config = DebateConfig.model_validate(template.debate_defaults)
        got = (config.min_turns_per_agent, config.max_rounds, config.plenary, config.plenary_turns_per_agent)
        assert got == EXPECTED[template.slug]


def test_template_files_are_importable_as_package_resources() -> None:
    folder = resources.files("src").joinpath("templates", "situations")
    names = sorted(e.name for e in folder.iterdir() if e.name.endswith(".json"))
    assert names == [f"{slug}.json" for slug in SLUGS]
    data = json.loads(folder.joinpath("reunion.json").read_text(encoding="utf-8"))
    assert data["slug"] == "reunion"


def test_pyproject_declares_the_template_package_data() -> None:
    import tomllib

    root = Path(__file__).resolve().parent.parent
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert "templates/situations/*.json" in config["tool"]["setuptools"]["package-data"]["src"]


def test_get_unknown_template_is_not_found() -> None:
    with pytest.raises(NotFound):
        TemplateStore().get("nope")


def test_a_damaged_template_is_skipped_with_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "templates"
    folder.mkdir()
    good = resources.files("src").joinpath("templates", "situations", "reunion.json").read_text(encoding="utf-8")
    (folder / "reunion.json").write_text(good, encoding="utf-8")
    (folder / "roto.json").write_text("{ not json", encoding="utf-8")
    bad = json.loads(good) | {"slug": "malo", "debate_defaults": {"max_rounds": 99}}
    (folder / "malo.json").write_text(json.dumps(bad), encoding="utf-8")
    one_role = json.loads(good) | {"slug": "uno", "roles": json.loads(good)["roles"][:1]}
    (folder / "uno.json").write_text(json.dumps(one_role), encoding="utf-8")
    monkeypatch.setattr("src.storage.templates._templates_dir", lambda: folder)
    templates, warnings = TemplateStore().list_templates()
    assert [t.slug for t in templates] == ["reunion"]
    assert len(warnings) == 3
    assert all("Plantilla ignorada" in w for w in warnings)


def test_defaults_outside_the_allowed_subset_are_rejected() -> None:
    raw = json.loads(
        resources.files("src").joinpath("templates", "situations", "reunion.json").read_text(encoding="utf-8")
    )
    raw["debate_defaults"] = {"seed": 3}
    with pytest.raises(ValueError):
        SituationTemplate.model_validate(raw)


def test_create_from_template_matches_a_normal_create(data_root: Path, real_cast: Path) -> None:
    template = TemplateStore().get("juicio")
    situation = template_service.create_from_template("juicio", "Caso uno", ["alvaro", "pepe"])
    assert situation.template == "juicio"
    store = SituationStore(DataLayout(data_root))
    assert store.read_brief("caso-uno").strip() == template.brief_skeleton.strip()
    stored = json.loads((data_root / "situations" / "caso-uno" / "situation.json").read_text(encoding="utf-8"))
    assert stored["template"] == "juicio"
    assert stored["debate_defaults"]["min_turns_per_agent"] == 4
    assert stored["debate_defaults"]["plenary_turns_per_agent"] == 2

    situation_service.create(
        "Caso dos", ["alvaro", "pepe"], brief=template.brief_skeleton, debate_defaults=template.debate_config()
    )
    other = json.loads((data_root / "situations" / "caso-dos" / "situation.json").read_text(encoding="utf-8"))
    for doc in (stored, other):
        for key in ("slug", "title", "created_at", "updated_at", "template"):
            doc.pop(key, None)
    assert stored == other
    assert sorted(p.name for p in (data_root / "situations" / "caso-uno").iterdir()) == sorted(
        p.name for p in (data_root / "situations" / "caso-dos").iterdir()
    )


def test_old_situation_without_template_loads_and_round_trips(data_root: Path, real_cast: Path) -> None:
    folder = data_root / "situations" / "vieja"
    folder.mkdir()
    (folder / "situation.json").write_text(
        json.dumps({"schema_version": 2, "slug": "vieja", "title": "Vieja", "agents": ["alvaro", "pepe"], "futuro": 7}),
        encoding="utf-8",
    )
    situation = situation_service.get("vieja")
    assert situation.template is None
    situation_service.add_agent("vieja", "elena-marchetti")
    stored = json.loads((folder / "situation.json").read_text(encoding="utf-8"))
    assert stored["futuro"] == 7


def test_gaps_keep_the_situation_step_pending_only_for_template_situations(
    data_root: Path, real_cast: Path
) -> None:
    template_service.create_from_template("reunion", "Mesa", ["alvaro", "pepe"])
    for agent in ("alvaro", "pepe"):
        situation_service.set_private("mesa", agent, "secreto")
    step = workspace_status("mesa").step("situacion")
    assert step.state == "pendiente"
    assert "huecos de la plantilla ([[...]])" in step.reason_es
    assert step.action is not None and step.action.key == "write_brief"

    situation_service.set_brief("mesa", "Brief completo sin huecos.")
    assert workspace_status("mesa").step("situacion").state == "hecho"

    # A normal situation with the same marker in its brief is not checked (R-TPL-7).
    situation_service.create("Normal", ["alvaro", "pepe"], brief="Texto con [[corchetes]] literales.")
    for agent in ("alvaro", "pepe"):
        situation_service.set_private("normal", agent, "secreto")
    assert workspace_status("normal").step("situacion").state == "hecho"


def test_duplicate_keeps_the_template_field(data_root: Path, real_cast: Path) -> None:
    template_service.create_from_template("negociacion", "Trato", ["alvaro", "pepe"])
    copy = situation_service.duplicate("trato", "Trato dos")
    assert copy.template == "negociacion"


def test_tools_menu_lists_the_templates(data_root: Path) -> None:
    ctx, _ = make_ctx(["plantillas", "b"])
    tools_menu(ctx)
    text = screen_text(ctx)
    for title in ("Reunión", "Negociación", "Juicio"):
        assert title in text


def test_new_situation_from_template_in_the_tui(
    data_root: Path, real_cast: Path, make_v2: Callable[..., Any]
) -> None:
    # n, plantilla, reunion, name, role 1 = alvaro, role 2 = pepe, roles 3-4 skipped,
    # brief block (editor-less) with the gaps filled, no private text, then leave.
    answers = ["n", "plantilla", "reunion", "Mesa Z", "alvaro", "pepe", "", "",
               "2", "Brief ya relleno.", ".fin", "n", "n", "b", "q"]
    ctx, _ = make_ctx(answers)
    assert run_tui(ctx) == 0
    situation = situation_service.get("mesa-z")
    assert situation.agents == ["alvaro", "pepe"]
    assert situation.template == "reunion"
    assert situation.debate_defaults.min_turns_per_agent == 3
    assert situation.debate_defaults.plenary is True


def test_a_template_flow_with_fewer_than_two_agents_keeps_the_topic(
    data_root: Path, real_cast: Path
) -> None:
    ctx, _ = make_ctx(["n", "plantilla", "juicio", "Caso", "alvaro", "", "", "", "q"])
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    assert "Necesitas al menos 2 personajes." in text
    assert "Tu tema 'Caso' quedó guardado. Le faltan personajes" in text
    situation = situation_service.get("caso")
    assert situation.agents == ["alvaro"]
    assert situation.template == "juicio"  # the model's settings were applied on the name
    assert situation.debate_defaults.min_turns_per_agent == EXPECTED["juicio"][0]  # the model's settings were applied on the name
    assert GAP_MARKER in situation_service.show("caso").brief  # and so was its description skeleton
    status = workspace_status("caso")
    assert status.step("situacion").state == "pendiente"
    assert "Faltan personajes: necesitas al menos 2." in texts.step_reason(status.step("situacion"), {})


PROPOSED = {
    "slug": "lucia", "name": "Lucía", "archetype": "jurista", "values": ["orden"],
    "speaking_style": "pausado", "red_lines": ["no mentir"], "background": "x", "description": "x",
    "persuasibility": 4, "assertiveness": 6, "verbosity": 3, "emotionality": 2, "argument_style": "authority",
}


def test_a_template_flow_keeps_the_first_character_when_the_second_creation_fails(
    data_root: Path, real_cast: Path
) -> None:
    from src.errors import LLMError
    from src.llm.fake import FakeRuntime

    runtime = FakeRuntime({"one_shot": [json.dumps(PROPOSED), LLMError("la IA no respondió")]})
    # role 1: create with the AI (saved at once, then leave the review); role 2: the AI fails; roles 3-4 skipped
    answers = ["n", "plantilla", "reunion", "Mesa AI", "c", "Una jurista", ".fin", "q",
               "c", "Otra persona", ".fin", "", "", "q"]
    ctx, reader = make_ctx(answers, runtime=runtime)
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    assert "Guardado: Lucía." in text
    assert "la IA no respondió" in text
    assert "Tu tema 'Mesa AI' quedó guardado. Le faltan personajes" in text
    assert situation_service.get("mesa-ai").agents == ["lucia"]
    assert not any("¿Guardar" in prompt for prompt in reader.prompts)
    assert json.loads((real_cast / "lucia.json").read_text(encoding="utf-8"))["params_reviewed"] is False


def test_a_template_flow_keeps_the_topic_and_first_agent_on_ctrl_c_in_the_second_role(
    data_root: Path, real_cast: Path
) -> None:
    ctx, _ = make_ctx(["n", "plantilla", "reunion", "Mesa C", "alvaro", KeyboardInterrupt, "q"])
    assert run_tui(ctx) == 0
    assert situation_service.get("mesa-c").agents == ["alvaro"]
    assert "Tu tema 'Mesa C' quedó guardado" in screen_text(ctx)


def test_a_template_flow_keeps_going_when_the_ai_character_is_not_saved(
    data_root: Path, real_cast: Path
) -> None:
    from src.llm.fake import FakeRuntime

    runtime = FakeRuntime({"one_shot": []})
    # role 1: "c" and an empty description (nothing saved, said plainly); roles 2 and 3: alvaro, pepe
    answers = ["n", "plantilla", "reunion", "Mesa N", "c", ".fin", "alvaro", "pepe", "", "2", "Texto.", ".fin", "n", "n", "b", "q"]
    ctx, _ = make_ctx(answers, runtime=runtime)
    assert run_tui(ctx) == 0
    assert "No se guardó ningún personaje para este papel." in screen_text(ctx)
    assert situation_service.get("mesa-n").agents == ["alvaro", "pepe"]


def test_an_empty_topic_is_saved_on_its_name_and_shows_as_pending(
    data_root: Path, real_cast: Path
) -> None:
    ctx, _ = make_ctx(["n", "vacia", "Mesa vacía", KeyboardInterrupt, "q"])
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    assert "Tu tema 'Mesa vacía' quedó guardado. Le faltan personajes" in text
    assert situation_service.get("mesa-vacia").agents == []
    assert [s.slug for s in situation_service.list_situations()] == ["mesa-vacia"]
    status = workspace_status("mesa-vacia")
    assert status.step("situacion").state == "pendiente"
    ctx, _ = make_ctx(["b"])
    workspace_screen(ctx, "mesa-vacia")
    assert "Faltan personajes: necesitas al menos 2." in screen_text(ctx)
    ctx, _ = make_ctx(["q"])
    assert run_tui(ctx) == 0
    assert "Mesa vacía" in screen_text(ctx)  # the hub lists it


def test_a_topic_with_one_character_is_completed_later_and_the_debate_is_refused(
    data_root: Path, real_cast: Path
) -> None:
    from src.errors import InvalidInput
    from src.services import debates as debate_service

    situation_service.create("Pocos", [], allow_empty=True)
    situation_service.set_brief("pocos", "Un tema.")
    situation_service.add_agent("pocos", "alvaro")
    with pytest.raises(InvalidInput, match="al menos"):
        debate_service.prepare_debate("pocos")
    ctx, _ = make_ctx(["agents", "add", "pepe", "b", "b"])
    situation_screen(ctx, "pocos")
    assert situation_service.get("pocos").agents == ["alvaro", "pepe"]


def test_the_empty_path_still_asks_before_replacing_and_creates_a_full_topic(
    data_root: Path, real_cast: Path
) -> None:
    ctx, _ = make_ctx(["Mesa llena", "alvaro, pepe", "Descripción.", ".fin", "n", "n"])
    assert new_situation(ctx) == "mesa-llena"
    assert situation_service.get("mesa-llena").agents == ["alvaro", "pepe"]
    assert situation_service.create("Mesa llena", ["alvaro", "pepe"], overwrite=True)  # overwrite rule intact
    with pytest.raises(Conflict):
        situation_service.create("Mesa llena", ["alvaro", "pepe"])
    with pytest.raises(InvalidInput):
        situation_service.create("Otra", [])  # the CLI path still needs an agent


def test_cli_situation_templates_lists_them(data_root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["situation", "templates"]) == 0
    out = capsys.readouterr().out
    for slug in SLUGS:
        assert slug in out


def test_cli_init_with_template(
    data_root: Path, real_cast: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    feed_input(monkeypatch, ["alvaro, pepe", "privado uno", "EOF", "privado dos", "EOF"])
    assert main(["situation", "init", "--name", "Mesa", "--template", "reunion"]) == 0
    situation = situation_service.get("mesa")
    assert situation.template == "reunion"
    assert situation.debate_defaults.max_rounds == 2


def test_cli_init_with_unknown_template_fails(data_root: Path) -> None:
    assert main(["situation", "init", "--name", "Mesa", "--template", "nope"]) != 0


def test_an_unknown_or_repeated_pick_is_explained_and_asked_again(
    data_root: Path, real_cast: Path
) -> None:
    answers = ["n", "plantilla", "reunion", "Mesa Y", "zzz-no-existe", "alvaro", "alvaro", "pepe", "", "",
               "2", "Brief ya relleno.", ".fin", "n", "n", "b", "q"]
    ctx, _ = make_ctx(answers)
    assert run_tui(ctx) == 0
    text = screen_text(ctx)
    assert text.count("No entendí esa opción") == 2  # an unknown name, and a character already chosen
    assert situation_service.get("mesa-y").agents == ["alvaro", "pepe"]


# -- replacing an existing topic writes nothing until the final yes -------------------------------


def _existing_topic() -> tuple[Any, ...]:
    """A topic with its own brief, debate settings and model; returns what a replace must not touch."""
    template_service.create_from_template("juicio", "Mesa", ["alvaro", "pepe"])
    situation_service.set_brief("mesa", "Descripción original.")
    return _snapshot()


def _snapshot() -> tuple[Any, ...]:
    situation = situation_service.get("mesa")
    brief = situation_service.show("mesa").brief
    return (situation.agents, brief, situation.debate_defaults.model_dump(), situation.template)


REPLACE_TEMPLATE = ["n", "plantilla", "reunion", "Mesa", "2"]  # model, name, then "Reemplazarlo"
REPLACE_EMPTY = ["n", "vacia", "Mesa", "2"]


@pytest.mark.parametrize(
    ("head", "tail"),
    [
        (REPLACE_TEMPLATE, [KeyboardInterrupt, "q"]),
        (REPLACE_TEMPLATE, ["b", "q"]),
        (REPLACE_TEMPLATE, ["", "", "", "", "q"]),  # nobody picked
        (REPLACE_TEMPLATE, ["alvaro", "pepe", "", "", "n", "q"]),  # No at the final question
        (REPLACE_EMPTY, [KeyboardInterrupt, "q"]),
        (REPLACE_EMPTY, ["1, 2", "n", "q"]),  # No at the final question
    ],
)
def test_leaving_a_replace_keeps_the_old_topic_exactly(
    head: list[Any], tail: list[Any], data_root: Path, real_cast: Path
) -> None:
    before = _existing_topic()
    ctx, reader = make_ctx([*head, *tail])
    assert run_tui(ctx) == 0
    assert _snapshot() == before
    assert "El tema 'Mesa' sigue como estaba" in screen_text(ctx).replace("\n", " ")
    if tail[-2] == "n":
        assert any("¿Reemplazar el tema 'Mesa'?" in prompt for prompt in reader.prompts)


def test_an_ai_error_while_replacing_keeps_the_old_topic_and_the_new_character(
    data_root: Path, real_cast: Path
) -> None:
    from src.errors import LLMError
    from src.llm.fake import FakeRuntime

    before = _existing_topic()
    runtime = FakeRuntime({"one_shot": [json.dumps(PROPOSED), LLMError("la IA no respondió")]})
    answers = [*REPLACE_TEMPLATE, "c", "Una jurista", ".fin", "q", "c", "Otra", ".fin", "", "", "q"]
    ctx, _ = make_ctx(answers, runtime=runtime)
    assert run_tui(ctx) == 0
    assert _snapshot() == before
    assert (real_cast / "lucia.json").exists()  # a new character is a new thing: saved, but not attached
    assert "la IA no respondió" in screen_text(ctx)


def test_yes_at_the_final_question_applies_the_replacement(data_root: Path, real_cast: Path) -> None:
    _existing_topic()
    answers = [*REPLACE_TEMPLATE, "marcus-vale", "alvaro", "", "", "s", "2", "Brief nuevo.", ".fin", "n", "n", "b", "q"]
    ctx, reader = make_ctx(answers)
    assert run_tui(ctx) == 0
    situation = situation_service.get("mesa")
    assert situation.agents == ["marcus-vale", "alvaro"] and situation.template == "reunion"
    assert any("Cambian sus personajes y su descripción" in prompt for prompt in reader.prompts)

    ctx, _ = make_ctx(["Mesa", "2", "pepe, alvaro", "s", ".fin", "n", "n"])
    assert new_situation(ctx) == "mesa"
    assert situation_service.get("mesa").agents == ["pepe", "alvaro"]
