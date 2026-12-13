"""--fake is an honest offline demo: every LLM call is simulated and everything is labelled."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.config import load_config
from src.main import main
from tests.test_cli_phase1 import feed_input


def run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main(argv)
    return code, capsys.readouterr().out


def test_the_whole_pipeline_runs_offline_and_is_labelled_as_demo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "demo-root"
    base = ["--data-root", str(root), "--fake", "--plain"]
    # No real runtime may ever be opened in demo mode.
    monkeypatch.setattr("src.llm.opencode_adapter.OpencodeRuntime", None, raising=False)

    code, out = run([*base, "cast", "generate", "--count", "3"], capsys)
    assert code == 0 and "MODO DEMO" in out and "demo-ines" in out

    feed_input(
        monkeypatch,
        ["Brief de prueba.", "EOF", "demo-ines, demo-marcos, demo-olga"]
        + ["Secreto uno.", "EOF", "Secreto dos.", "EOF", "Secreto tres.", "EOF"],
    )
    code, out = run([*base, "situation", "init", "--name", "Piloto"], capsys)
    assert code == 0, out

    code, out = run([*base, "briefing", "build", "--situation", "piloto"], capsys)
    assert code == 0 and "MODO DEMO" in out
    code, _ = run([*base, "briefing", "accept", "--situation", "piloto"], capsys)
    assert code == 0

    code, out = run([*base, "debate", "run", "--situation", "piloto", "--max-rounds", "1", "--no-input"], capsys)
    assert code == 0, out
    assert "MODO DEMO" in out and "RESULTADO" in out

    files = sorted((root / "situations" / "piloto" / "debates").glob("*.json"))
    assert len(files) == 1 and "-demo-" in files[0].name  # marker in the filename
    record = json.loads(files[0].read_text(encoding="utf-8"))
    assert record["model"] == "demo" and record["demo"] is True and record["status"] == "completed"
    persona = json.loads(next((root / "cast").glob("demo-ines*.json")).read_text(encoding="utf-8"))
    assert persona["demo"] is True

    code, out = run([*base, "debate", "list"], capsys)
    assert "[DEMO]" in out
    code, out = run([*base, "debate", "replay", record["debate_id"], "--export", "md"], capsys)
    assert "MODO DEMO" in out and "Modelo: demo" in out
    code, out = run([*base, "debate", "replay", record["debate_id"]], capsys)
    assert "MODO DEMO" in out


def test_fake_after_the_subcommand_still_turns_demo_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "r"
    code, out = run(["--data-root", str(root), "--fake", "cast", "generate", "--count", "2"], capsys)
    assert code == 0 and "demo-" in out
    assert load_config().demo is True and load_config().model == "demo"


def test_without_fake_nothing_is_demo(tmp_path: Path) -> None:
    assert load_config().demo is False and load_config().model != "demo"


def test_demo_cast_proposal_is_one_valid_persona() -> None:
    from src.llm.fake import demo_runtime
    from src.services import cast as cast_service

    check = cast_service.propose_from_description("una jueza escéptica", demo_runtime())
    assert check.persona.slug.startswith("demo-") and "jueza" in check.persona.description


def test_the_tui_screens_and_the_live_panel_show_the_demo_banner() -> None:
    from src.ui.render import DebateView, debate_panel
    from src.ui.tui.hub import show_start
    from tests.tui_helpers import make_ctx, screen_text

    ctx, _ = make_ctx(demo=True)
    show_start(ctx, [])
    assert "PRUEBA: las respuestas son inventadas" in screen_text(ctx)
    plain_ctx, _ = make_ctx()
    show_start(plain_ctx, [])
    assert "PRUEBA" not in screen_text(plain_ctx)

    view = DebateView()
    view.demo = True
    assert "MODO DEMO" in view.header_text() and "MODO DEMO" in debate_panel(view).title
