"""Phase 2 CLI: status, persona proposal/review, overrides, briefings, migration, end to end."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.llm.fake import FakeRuntime
from src.main import main
from src.services import briefing as briefing_service
from tests.engine_helpers import ScriptedDebate
from tests.test_cli_phase1 import feed_input

LUCIA = {
    "slug": "lucia", "name": "Lucía", "archetype": "jurista", "values": ["orden"],
    "speaking_style": "pausado", "red_lines": ["no mentir"], "background": "x",
    "persuasibility": 4, "assertiveness": 6, "verbosity": 3, "emotionality": 2,
    "argument_style": "authority",
}


def brief_reply(stance: str = "a favor", confidence: int = 70) -> str:
    return json.dumps({"opinion": "Opinión.", "initial_stance": stance, "initial_confidence": confidence})


@pytest.fixture
def use_runtime(monkeypatch: pytest.MonkeyPatch):
    """Replace the runtime factory with a ``FakeRuntime`` and return it."""

    def install(script: Any) -> FakeRuntime:
        runtime = FakeRuntime(script)
        monkeypatch.setattr("src.ui.cli._open_runtime", lambda model=None: runtime)
        return runtime

    return install


# --- status --------------------------------------------------------------------------------


def test_status_prints_the_five_steps_and_one_suggestion(
    make_v2: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    make_v2("s")
    assert main(["situation", "status", "--name", "s"]) == 0
    out = capsys.readouterr().out
    for label in ("Situación", "Elenco", "Briefing", "Debate", "Resultado"):
        assert label in out
    assert out.count("Siguiente paso sugerido") == 1 and "Generar los briefings" in out
    assert "hecho" in out and "bloqueado" in out


def test_status_of_a_missing_situation_is_a_clean_error(
    data_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["situation", "status", "--name", "nada"]) == 1
    assert "no existe" in capsys.readouterr().out


# --- cast propose / review ------------------------------------------------------------------------


def test_propose_then_ok_saves_a_reviewed_persona(
    data_root: Path, use_runtime: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = use_runtime({"one_shot": [json.dumps({**LUCIA, "description": "x"})]})
    feed_input(monkeypatch, ["Una jurista pausada", "EOF", "ok"])

    assert main(["cast", "propose"]) == 0

    saved = json.loads((data_root / "cast" / "lucia.json").read_text(encoding="utf-8"))
    assert saved["params_reviewed"] is True and saved["argument_style"] == "authority"
    assert saved["assertiveness"] == 6 and runtime.closed


def test_an_invalid_proposed_value_is_shown_blocks_saving_and_is_fixed_by_hand(
    data_root: Path, use_runtime: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use_runtime({"one_shot": [json.dumps({**LUCIA, "persuasibility": 15})]})
    feed_input(monkeypatch, ["Descripción", "EOF", "ok", "persuasibility", "7", "ok"])

    assert main(["cast", "propose"]) == 0

    out = capsys.readouterr().out
    assert out.count("fuera del rango") >= 2  # shown on screen and again when 'ok' is refused
    assert json.loads((data_root / "cast" / "lucia.json").read_text(encoding="utf-8"))["persuasibility"] == 7


def test_cancelling_the_review_saves_nothing(
    data_root: Path, use_runtime: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_runtime({"one_shot": [json.dumps(LUCIA)]})
    feed_input(monkeypatch, ["Descripción", "EOF", "q"])
    assert main(["cast", "propose"]) == 1
    assert not list((data_root / "cast").iterdir())


def test_a_failed_proposal_is_a_clean_error(
    data_root: Path, use_runtime: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use_runtime({"one_shot": ["no es json"]})
    feed_input(monkeypatch, ["Descripción", "EOF"])
    assert main(["cast", "propose"]) == 1
    assert "JSON" in capsys.readouterr().out


def test_review_confirms_the_defaults_of_a_persona_without_parameters(
    data_root: Path, fixtures_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (data_root / "cast" / "legacy-lucia.json").write_bytes((fixtures_dir / "persona_no_params.json").read_bytes())
    assert main(["cast", "list"]) == 0
    assert "sin revisar" in capsys.readouterr().out

    feed_input(monkeypatch, ["ok", "s"])
    assert main(["cast", "review", "--slug", "legacy-lucia"]) == 0

    saved = json.loads((data_root / "cast" / "legacy-lucia.json").read_text(encoding="utf-8"))
    assert saved["params_reviewed"] is True and saved["persuasibility"] == 6
    assert saved["assertiveness"] == 5 and saved["argument_style"] == "logical"
    assert main(["cast", "list"]) == 0
    assert "sin revisar" not in capsys.readouterr().out.split("revisado")[-1]


def test_review_asks_before_overwriting_and_no_changes_the_file(
    real_cast: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = (real_cast / "alvaro.json").read_bytes()
    feed_input(monkeypatch, ["name", "Otro nombre", "ok", "n", "q"])
    assert main(["cast", "review", "--slug", "alvaro"]) == 1
    assert (real_cast / "alvaro.json").read_bytes() == before


def test_cast_edit_rejects_a_json_with_an_invalid_parameter(
    real_cast: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    before = (real_cast / "pepe.json").read_bytes()
    bad = json.loads(before)
    bad["persuasibility"] = 99
    feed_input(monkeypatch, [json.dumps(bad), "EOF"])
    assert main(["cast", "edit", "--slug", "pepe"]) == 1
    assert "fuera del rango" in capsys.readouterr().out
    assert (real_cast / "pepe.json").read_bytes() == before


def test_cast_create_saves_all_five_parameters_as_reviewed(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    feed_input(monkeypatch, ["nueva", "Nueva", "arq", "a, b", "3", "4", "5", "6", "ético", "", "", ""])
    assert main(["cast", "create"]) == 0
    saved = json.loads((data_root / "cast" / "nueva.json").read_text(encoding="utf-8"))
    assert (saved["persuasibility"], saved["assertiveness"], saved["verbosity"], saved["emotionality"]) == (3, 4, 5, 6)
    assert saved["argument_style"] == "ethical" and saved["params_reviewed"] is True


# --- overrides -------------------------------------------------------------------------------------


def test_override_commands_roundtrip(make_v2: Any, capsys: pytest.CaptureFixture[str]) -> None:
    make_v2("s")
    assert main(["override", "set", "--situation", "s", "--agent", "alvaro", "--stance", "en contra", "--confidence", "80"]) == 0
    assert main(["override", "show", "--situation", "s"]) == 0
    assert "alvaro: postura=en contra confianza=80" in capsys.readouterr().out
    assert main(["override", "clear", "--situation", "s", "--agent", "alvaro", "--field", "stance"]) == 0
    assert main(["override", "clear", "--situation", "s", "--agent", "alvaro"]) == 0
    assert main(["override", "show", "--situation", "s"]) == 0
    assert "No hay overrides" in capsys.readouterr().out


def test_override_errors_are_clean(make_v2: Any, capsys: pytest.CaptureFixture[str]) -> None:
    make_v2("s")
    assert main(["override", "set", "--situation", "s", "--agent", "pedro", "--stance", "a favor"]) == 1
    assert main(["override", "set", "--situation", "s", "--agent", "alvaro", "--confidence", "500"]) == 1
    assert main(["override", "set", "--situation", "s", "--agent", "../x", "--stance", "a favor"]) == 1
    assert capsys.readouterr().out.count("Error:") == 3


# --- briefing ------------------------------------------------------------------------------------------


def test_briefing_build_show_accept(
    make_v2: Any, use_runtime: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    make_v2("s")
    runtime = use_runtime({"one_shot": [brief_reply(), brief_reply("en contra", 55)]})
    assert main(["briefing", "build", "--situation", "s"]) == 0
    out = capsys.readouterr().out
    assert "[1/2] alvaro" in out and "[2/2] pepe" in out and "ejecución r001" in out
    assert runtime.closed

    assert main(["briefing", "show", "--situation", "s"]) == 0
    assert "sin revisar" in capsys.readouterr().out
    assert main(["briefing", "accept", "--situation", "s"]) == 0
    assert briefing_service.review_get("s", "pepe").reviewed


def test_a_failed_briefing_exits_1_and_names_the_agent(
    make_v2: Any, use_runtime: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    make_v2("s")
    use_runtime({"one_shot": [brief_reply(), "basura"]})
    assert main(["briefing", "build", "--situation", "s"]) == 1
    out = capsys.readouterr().out
    assert "falló el briefing de 'pepe'" in out and "--agents pepe" in out
    assert briefing_service.review_get("s", "pepe").status == "failed"


def test_rebuilding_asks_before_discarding_reviewed_briefings(
    make_v2: Any, use_runtime: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_v2("s")
    use_runtime({"one_shot": [brief_reply(), brief_reply()]})
    assert main(["briefing", "build", "--situation", "s"]) == 0
    assert main(["briefing", "accept", "--situation", "s"]) == 0

    use_runtime({"one_shot": []})
    feed_input(monkeypatch, ["n"])
    assert main(["briefing", "build", "--situation", "s"]) == 1
    assert briefing_service.review_get("s", "alvaro").reviewed


def test_new_run_flag_is_the_explicit_rerun(make_v2: Any, use_runtime: Any, data_root: Path) -> None:
    make_v2("s")
    use_runtime({"one_shot": [brief_reply(), brief_reply()]})
    assert main(["briefing", "build", "--situation", "s"]) == 0
    use_runtime({"one_shot": [brief_reply(), brief_reply()]})
    assert main(["briefing", "build", "--situation", "s", "--new-run"]) == 0
    assert sorted(p.name for p in (data_root / "situations" / "s" / "runs").iterdir()) == ["r001", "r002"]


def test_briefing_review_loop_edits_and_accepts(
    make_v2: Any, use_runtime: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_v2("s")
    use_runtime({"one_shot": [brief_reply(), brief_reply()]})
    assert main(["briefing", "build", "--situation", "s"]) == 0
    feed_input(
        monkeypatch,
        ["p", "en contra", "c", "abc", "c", "33", "e", "Nueva opinión", "EOF", "a", "zz", "s"],
    )
    assert main(["briefing", "review", "--situation", "s"]) == 0
    alvaro = briefing_service.review_get("s", "alvaro")
    assert (alvaro.initial_stance, alvaro.initial_confidence, alvaro.opinion) == ("en contra", 33, "Nueva opinión")
    assert alvaro.reviewed and not briefing_service.review_get("s", "pepe").reviewed


def test_the_debate_refuses_to_start_naming_the_agents(
    make_v2: Any, use_runtime: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    make_v2("s")
    use_runtime({"one_shot": [brief_reply(), "basura"]})
    assert main(["briefing", "build", "--situation", "s"]) == 1
    capsys.readouterr()
    monkeypatch.setattr("src.ui.cli._open_runtime", lambda model=None: pytest.fail("the debate must not start"))
    assert main(["debate", "run", "--situation", "s"]) == 1
    out = capsys.readouterr().out
    assert "No se puede iniciar el debate" in out and "briefing fallido: pepe" in out


# --- situations ------------------------------------------------------------------------------------------


def test_add_and_remove_agent_commands(make_v2: Any, capsys: pytest.CaptureFixture[str]) -> None:
    make_v2("s")
    assert main(["situation", "add-agent", "--name", "s", "--agent", "marcus-vale"]) == 0
    assert "alvaro, pepe, marcus-vale" in capsys.readouterr().out
    assert main(["situation", "remove-agent", "--name", "s", "--agent", "marcus-vale"]) == 0
    assert main(["situation", "remove-agent", "--name", "s", "--agent", "marcus-vale"]) == 1


def test_private_edit_adds_an_unlisted_agent_and_saves(
    make_v2: Any, data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_v2("s")
    feed_input(monkeypatch, ["Nuevo secreto", "EOF"])
    assert main(["situation", "private", "edit", "--situation", "s", "--agent", "marcus-vale"]) == 0
    assert (data_root / "situations" / "s" / "private" / "marcus-vale.md").read_text(encoding="utf-8") == "Nuevo secreto\n"
    assert "marcus-vale" in json.loads((data_root / "situations" / "s" / "situation.json").read_text(encoding="utf-8"))["agents"]


def test_situation_init_offers_the_cast_picker_and_saves_as_it_goes(
    real_cast: Path, data_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # "1" and "4" come from the numbered cast list (alvaro, pepe sorted: alvaro=1 ... pepe=4).
    feed_input(monkeypatch, ["Brief", "EOF", "1, 4", "secreto a", "EOF", KeyboardInterrupt])
    assert main(["situation", "init", "--name", "Mesa"]) == 130
    out = capsys.readouterr().out
    assert "reutilizar" in out and "alvaro" in out
    folder = data_root / "situations" / "mesa"
    saved = json.loads((folder / "situation.json").read_text(encoding="utf-8"))
    assert saved["agents"] == ["alvaro", "pepe"]
    assert (folder / "brief.md").read_text(encoding="utf-8") == "Brief\n"
    assert (folder / "private" / "alvaro.md").read_text(encoding="utf-8") == "secreto a\n"
    assert not (folder / "private" / "pepe.md").exists()


# --- hub ---------------------------------------------------------------------------------------------------




# --- end to end ----------------------------------------------------------------------------------------------


def test_end_to_end_flow_over_a_temp_data_root(
    tmp_path: Path, use_runtime: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "e2e"
    base = ["--data-root", str(root)]
    runtime = use_runtime({"one_shot": []})

    def run(argv: list[str], answers: list[Any] | None = None) -> int:
        if answers is not None:
            feed_input(monkeypatch, answers)
        code = main([*base, *argv])
        print(f"$ {' '.join(argv)}  -> exit {code}")
        return code

    for slug, params in (("ana", (3, 8, 4, 2, "authority")), ("bruno", (8, 3, 9, 7, "anecdotal"))):
        runtime.script = {"one_shot": [json.dumps({**LUCIA, "slug": slug, "name": slug.title(),
                                                   "persuasibility": params[0], "assertiveness": params[1],
                                                   "verbosity": params[2], "emotionality": params[3],
                                                   "argument_style": params[4]})]}
        runtime._counts.clear()
        assert run(["cast", "propose"], [f"Describe a {slug}", "EOF", "ok"]) == 0

    assert run(["situation", "init", "--name", "Mesa de prueba"],
               ["Debate sobre la nueva sede", "EOF", "ana, bruno", "Ana sabe A", "EOF", "Bruno sabe B", "EOF"]) == 0
    assert run(["override", "set", "--situation", "mesa-de-prueba", "--agent", "ana",
                "--stance", "a favor", "--confidence", "85"]) == 0

    runtime.script = {"one_shot": [brief_reply("en contra", 40), brief_reply("a favor", 10)]}
    runtime._counts.clear()
    assert run(["briefing", "build", "--situation", "mesa-de-prueba"]) == 0
    ana = json.loads(next(root.glob("situations/mesa-de-prueba/runs/r001/briefings.json")).read_text(encoding="utf-8"))["briefings"]["ana"]
    assert ana["initial_stance"] == "a favor" and ana["initial_confidence"] == 85  # overrides win

    assert run(["briefing", "accept", "--situation", "mesa-de-prueba"]) == 0
    assert run(["situation", "status", "--name", "mesa-de-prueba"]) == 0
    out = capsys.readouterr().out
    assert "Siguiente paso sugerido: Iniciar el debate" in out

    runtime.script = ScriptedDebate({"ana": ("a favor", 85, 5, 5, 10), "bruno": ("en contra", 60, 5, 5, 10)})
    runtime._counts.clear()
    assert run(["debate", "run", "--situation", "mesa-de-prueba", "--min-turns", "2", "--max-rounds", "1",
                "--no-input"]) == 0
    saved = list((root / "situations" / "mesa-de-prueba" / "debates").glob("*.json"))
    assert len(saved) == 1 and json.loads(saved[0].read_text(encoding="utf-8"))["status"] == "completed"
    assert "RESULTADO: empate" in capsys.readouterr().out


