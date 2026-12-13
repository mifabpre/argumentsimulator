"""Interview screens and CLI: scripted input, fake runtime, nothing saved unless asked."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.llm.fake import FakeRuntime
from src.main import main
from src.services import briefing as briefing_service
from src.storage.paths import DataLayout
from src.storage.personas import PersonaStore
from src.ui.tui.cast_screen import cast_screen, review_persona
from src.ui.tui.interview_screen import interview_screen
from tests.tui_helpers import make_ctx, screen_text

LABEL = "interview-pepe"


def ok(answer: str, red_line: Any = None) -> str:
    return json.dumps({"answer": answer, "red_line": red_line})


def test_option_i_of_the_cast_step_interviews_an_agent_and_saves_nothing(
    make_v2: Any, data_root: Path
) -> None:
    make_v2("s")
    before = (data_root / "cast" / "pepe.json").read_bytes()
    runtime = FakeRuntime({LABEL: ["listo", ok("Respuesta de Pepe.", {"index": 2, "explanation": "x"})]})
    # i, pick pepe, no context, 1 question, end of questions, back out of the interview, back out of the step
    ctx, reader = make_ctx(["i", "pepe", "", "¿Qué piensas?", "", "b", "b"], runtime=runtime)

    cast_screen(ctx, "s")

    text = screen_text(ctx)
    assert "Pregúntale lo que quieras para ver cómo responde. Esto no es un debate y no se guarda." in text
    assert "Respuesta de Pepe." in text and "Respuesta de 18 letras (máximo" in text
    assert "⚑ Dijo algo que no acepta:" in text
    assert "No acepta 1" in text and "cuánto se deja convencer" in text
    assert any("¿Quieres que conozca el tema y sus secretos?" in prompt for prompt in reader.prompts)
    assert runtime.closed and len(runtime.calls) == 2
    assert (data_root / "cast" / "pepe.json").read_bytes() == before
    assert not (data_root / "interviews").exists()


def test_edit_a_field_and_ask_again_uses_a_new_session_and_the_edited_draft(
    make_v2: Any, data_root: Path
) -> None:
    make_v2("s")
    before = (data_root / "cast" / "pepe.json").read_bytes()
    runtime = FakeRuntime({LABEL: ["listo", ok("Uno."), "listo", ok("Dos.")]})
    ctx, reader = make_ctx(
        ["i", "pepe", "", "¿Hola?", "", "e", "persuasibility", "2", "r", "b", "n", "b"],
        runtime=runtime,
    )

    cast_screen(ctx, "s")

    prompts_sent = [prompt for _, prompt in runtime.calls]
    assert "Persuasibilidad 3/10" in prompts_sent[0] and "Persuasibilidad 2/10" in prompts_sent[2]
    assert len(runtime.calls) == 4
    assert any("Cambiaste al personaje" in prompt for prompt in reader.prompts)
    assert (data_root / "cast" / "pepe.json").read_bytes() == before  # answered "n": not saved


def test_the_context_is_offered_and_sent_when_accepted(make_v2: Any, data_root: Path) -> None:
    make_v2("s")
    briefing_service.build_briefings(
        "s",
        FakeRuntime({"one_shot": [json.dumps({"opinion": "OP", "initial_stance": "a favor", "initial_confidence": 60})] * 2}),
    )
    runtime = FakeRuntime({LABEL: ["listo", ok("Hola.")]})
    ctx, _ = make_ctx(["i", "pepe", "s", "¿Hola?", "", "b", "b"], runtime=runtime)
    cast_screen(ctx, "s")
    priming = runtime.calls[0][1]
    assert "Secreto de pepe." in priming and "Brief compartido." in priming
    assert "Secreto de alvaro" not in priming


def test_save_log_only_when_the_user_picks_g(make_v2: Any, data_root: Path) -> None:
    make_v2("s")
    runtime = FakeRuntime({LABEL: ["listo", ok("Hola.")]})
    ctx, _ = make_ctx(["i", "pepe", "", "¿Hola?", "", "g", "b", "b"], runtime=runtime)
    cast_screen(ctx, "s")
    logs = list((data_root / "interviews" / "pepe").glob("*.json"))
    assert len(logs) == 1 and "Guardé esta conversación de prueba." in screen_text(ctx)


def test_the_persona_editor_command_entrevista_runs_the_interview_without_saving(
    real_cast: Path, data_root: Path
) -> None:
    draft = dict(PersonaStore(DataLayout(data_root)).load("pepe").raw)
    before = (real_cast / "pepe.json").read_bytes()
    runtime = FakeRuntime({LABEL: ["listo", ok("Probando.")]})
    ctx, reader = make_ctx(["entrevista", "¿Hola?", "", "b", "q"], runtime=runtime)

    saved = review_persona(ctx, draft, existing=True)

    assert saved is False and "Probando." in screen_text(ctx)
    assert not any("conozca el tema" in prompt for prompt in reader.prompts)  # tools menu: no situation
    assert (real_cast / "pepe.json").read_bytes() == before
    assert not (data_root / "interviews").exists()


def test_ctrl_c_goes_up_one_level_and_writes_nothing(real_cast: Path, data_root: Path) -> None:
    draft = dict(PersonaStore(DataLayout(data_root)).load("pepe").raw)
    runtime = FakeRuntime({LABEL: ["listo", ok("x")]})
    ctx, _ = make_ctx([KeyboardInterrupt], runtime=runtime)
    assert interview_screen(ctx, draft) == draft
    assert runtime.calls == []

    runtime2 = FakeRuntime({LABEL: ["listo", ok("x")]})
    ctx2, _ = make_ctx(["¿Hola?", "", KeyboardInterrupt], runtime=runtime2)
    assert interview_screen(ctx2, draft) == draft
    assert not (data_root / "interviews").exists()


def test_a_failed_interview_shows_the_error_and_the_menu_still_works(real_cast: Path, data_root: Path) -> None:
    draft = dict(PersonaStore(DataLayout(data_root)).load("pepe").raw)
    runtime = FakeRuntime({LABEL: ["listo", "prosa", "prosa"]})
    ctx, _ = make_ctx(["¿Hola?", "", "g", "b"], runtime=runtime)
    interview_screen(ctx, draft)
    assert "No respondió." in screen_text(ctx)
    logs = list((data_root / "interviews" / "pepe").glob("*.json"))  # g saves the failure too, as asked
    assert len(logs) == 1 and json.loads(logs[0].read_text(encoding="utf-8"))["answers"][0]["status"] == "failed"


# ---------------------------------------------------------------- CLI


def run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main(argv)
    return code, capsys.readouterr().out


def test_cast_interview_help_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["cast", "interview", "--help"])
    assert exc.value.code == 0
    assert "--question" in capsys.readouterr().out


def test_cast_interview_with_fake_runs_offline_and_saves_a_log_on_request(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "demo-root"
    base = ["--data-root", str(root), "--fake", "--plain"]
    code, _ = run([*base, "cast", "generate", "--count", "2"], capsys)
    assert code == 0

    code, out = run([*base, "cast", "interview", "--slug", "demo-ines", "--question", "¿Qué opinas?"], capsys)
    assert code == 0 and "Respuesta de entrevista de demostración" in out and "Longitud:" in out
    assert not (root / "interviews").exists()

    code, out = run(
        [*base, "cast", "interview", "--slug", "demo-ines", "--question", "a", "--question", "b", "--save-log"],
        capsys,
    )
    assert code == 0 and "Registro guardado" in out
    logs = list((root / "interviews" / "demo-ines").glob("*.json"))
    assert len(logs) == 1 and "-demo-" in logs[0].name
    assert json.loads(logs[0].read_text(encoding="utf-8"))["demo"] is True


def test_cast_interview_with_four_questions_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "demo-root"
    base = ["--data-root", str(root), "--fake", "--plain"]
    run([*base, "cast", "generate", "--count", "1"], capsys)
    argv = [*base, "cast", "interview", "--slug", "demo-ines"]
    for question in "abcd":
        argv += ["--question", question]
    code, out = run(argv, capsys)
    assert code == 1 and "entre 1 y 3" in out


def test_resubmitting_the_same_value_does_not_count_as_a_change(make_v2: Any, data_root: Path) -> None:
    make_v2("s")
    runtime = FakeRuntime({LABEL: ["listo", ok("Uno.")]})
    # e, persuasibility, Enter keeps the current value (the draft gets params_reviewed=False)
    ctx, reader = make_ctx(["i", "pepe", "", "¿Hola?", "", "e", "persuasibility", "3", "b", "b"], runtime=runtime)
    cast_screen(ctx, "s")
    assert not any("Has cambiado el personaje" in prompt for prompt in reader.prompts)
