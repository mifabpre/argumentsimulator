"""Prompter: lines, choices, numbers, confirmations, Ctrl+C and the multiline editor."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from src.ui.input import Back, Cancelled, EndOfInput
from tests.tui_helpers import make_ctx


def prompter(answers):
    ctx, reader = make_ctx(answers)
    return ctx.prompter, reader


def test_ctrl_c_at_any_prompt_is_cancelled_and_eof_is_end_of_input() -> None:
    p, _ = prompter([KeyboardInterrupt])
    with pytest.raises(Cancelled):
        p.ask_line("Nombre")
    p, _ = prompter([])
    with pytest.raises(EndOfInput):
        p.ask_line("Nombre")
    assert issubclass(EndOfInput, Cancelled) and issubclass(Back, Cancelled)


def test_choose_accepts_number_key_shortcut_and_back() -> None:
    options = [("uno", "Primera"), ("dos", "d) Segunda")]
    p, _ = prompter(["1", "dos", "d", "b", "9", "uno"])
    assert p.choose("Menú", options) == "uno"
    assert p.choose("Menú", options) == "dos"
    assert p.choose("Menú", options) == "dos"
    with pytest.raises(Back):
        p.choose("Menú", options)
    assert p.choose("Menú", options) == "uno"  # "9" was re-asked with a warning


def test_ask_line_empty_cancels_without_default_and_keeps_default_otherwise() -> None:
    p, _ = prompter(["", "", "  hola  "])
    with pytest.raises(Cancelled):
        p.ask_line("X")
    assert p.ask_line("X", default="d") == "d"
    assert p.ask_line("X") == "hola"


def test_ask_int_reasks_on_invalid_input_with_a_spanish_warning() -> None:
    ctx, _ = make_ctx(["abc", "99", "7"])
    assert ctx.prompter.ask_int("Turnos", 1, 20) == 7
    text = ctx.console.export_text()
    assert "no es un número entero" in text and "entre 1 y 20" in text


def test_ask_int_default_and_back() -> None:
    p, _ = prompter(["", "b"])
    assert p.ask_int("N", 1, 5, default=3) == 3
    with pytest.raises(Back):
        p.ask_int("N", 1, 5)


def test_confirm_defaults_to_no_and_only_accepts_explicit_yes() -> None:
    p, _ = prompter(["", "s", "SI", "n", "quizás", KeyboardInterrupt])
    assert p.confirm("¿Seguro?") is False
    assert p.confirm("¿Seguro?") is True
    assert p.confirm("¿Seguro?") is True
    assert p.confirm("¿Seguro?", default=True) is False
    assert p.confirm("¿Seguro?") is False
    with pytest.raises(Cancelled):
        p.confirm("¿Seguro?")


# --- multiline ------------------------------------------------------------------------


def write_editor(tmp_path: Path, body: str) -> str:
    script = tmp_path / "fake_editor.py"
    script.write_text(
        "import sys\n"
        "path = sys.argv[1]\n"
        "head = open(path, encoding='utf-8').read()\n"
        f"open(path, 'w', encoding='utf-8').write(head + {body!r})\n",
        encoding="utf-8",
    )
    return str(script)


def test_multiline_uses_the_editor_and_strips_the_comment_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ARGSIM_EDITOR", write_editor(tmp_path, "# Título de markdown\nTexto del usuario\n"))
    ctx, _ = make_ctx([])
    result = ctx.prompter.ask_multiline("Brief", initial="previo\n", tmp_dir=tmp_path / "tmp")
    assert result == "previo\n# Título de markdown\nTexto del usuario"  # '#' lines survive; '#>' lines do not
    assert not list((tmp_path / "tmp").iterdir())  # the temp file is removed


def test_multiline_editor_result_empty_cancels(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARGSIM_EDITOR", write_editor(tmp_path, ""))
    ctx, _ = make_ctx([])
    assert ctx.prompter.ask_multiline("Brief", tmp_dir=tmp_path / "tmp") is None


def test_multiline_editor_failure_is_cancelled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = tmp_path / "bad.py"
    script.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
    monkeypatch.setenv("ARGSIM_EDITOR", str(script))
    ctx, _ = make_ctx([])
    with pytest.raises(Cancelled):
        ctx.prompter.ask_multiline("Brief", tmp_dir=tmp_path / "tmp")
    assert "código 3" in ctx.console.export_text()


def test_multiline_falls_back_to_the_fin_block_without_an_editor() -> None:
    # ARGSIM_EDITOR=none is the suite default. A pasted "EOF" line is plain content.
    ctx, _ = make_ctx(["primera", "EOF", "tercera", ".fin"])
    assert ctx.prompter.ask_multiline("Brief") == "primera\nEOF\ntercera"


def test_multiline_block_ends_on_eof_and_ctrl_c_cancels() -> None:
    ctx, _ = make_ctx(["solo una línea"])
    assert ctx.prompter.ask_multiline("Brief") == "solo una línea"
    ctx, _ = make_ctx(["algo", KeyboardInterrupt])
    with pytest.raises(Cancelled):
        ctx.prompter.ask_multiline("Brief")


def test_multiline_falls_back_when_the_editor_cannot_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ARGSIM_EDITOR", "definitely-not-an-editor-xyz")
    ctx, _ = make_ctx(["texto", ".fin"])
    assert ctx.prompter.ask_multiline("Brief", tmp_dir=tmp_path / "tmp") == "texto"
    assert "No se pudo abrir el editor" in ctx.console.export_text()


def test_python_scripts_run_with_the_current_interpreter(tmp_path: Path) -> None:
    from src.ui.input import run_editor

    script = tmp_path / "e.py"
    script.write_text("import sys\nopen(sys.argv[1], 'w').write(sys.executable)\n", encoding="utf-8")
    target = tmp_path / "f.txt"
    assert run_editor(str(script), target) == 0
    assert target.read_text() == sys.executable


# --- robust editor handling (Windows 11 Notepad may return at once) ---------------------------------


class Clock:
    """A fake monotonic clock: each editor run advances it by ``elapsed`` seconds."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def stub_prompter(answers, editor_body: str | None, elapsed: float, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """A prompter whose editor is a stub: appends ``editor_body`` (None: leaves the file as is)."""
    monkeypatch.setenv("ARGSIM_EDITOR", "stub-editor")
    ctx, reader = make_ctx(answers)
    clock = Clock()
    seen: list[Path] = []

    def runner(editor: str, path: Path) -> int:
        seen.append(path)
        clock.now += elapsed
        if editor_body is not None:
            path.write_text(path.read_text(encoding="utf-8") + editor_body, encoding="utf-8")
        return 0

    ctx.prompter._editor_runner = runner
    ctx.prompter._clock = clock
    return ctx, reader, seen


def test_a_fast_returning_editor_with_an_unchanged_file_makes_the_user_confirm_before_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, reader, seen = stub_prompter([""], None, 0.2, monkeypatch, tmp_path)
    editing = {"text": ""}

    # The user saves in the other window while we wait for Enter.
    def enter(prompt: str, completions=None) -> str:
        reader.prompts.append(prompt)
        seen[0].write_text(seen[0].read_text(encoding="utf-8") + "Texto escrito a mano\n", encoding="utf-8")
        editing["text"] = "saved"
        return ""

    ctx.prompter._read = enter
    assert ctx.prompter.ask_multiline("Brief", tmp_dir=tmp_path / "tmp") == "Texto escrito a mano"
    assert editing["text"] == "saved"
    text = ctx.console.export_text()
    assert "devolvió el control enseguida" in text and "pulsa Enter" in text
    assert not list((tmp_path / "tmp").iterdir())  # removed only AFTER the text was read


def test_a_normal_editor_run_does_not_ask_for_enter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, reader, _ = stub_prompter([], "Texto\n", 0.2, monkeypatch, tmp_path)
    assert ctx.prompter.ask_multiline("Brief", tmp_dir=tmp_path / "tmp") == "Texto"
    assert reader.prompts == []
    ctx, reader, _ = stub_prompter([], None, 30.0, monkeypatch, tmp_path)  # slow and unchanged: no Enter either
    assert ctx.prompter.ask_multiline("Brief", tmp_dir=tmp_path / "tmp") is None
    assert reader.prompts == []


def test_unchanged_content_asks_whether_to_keep_the_old_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, reader, _ = stub_prompter(["s"], None, 30.0, monkeypatch, tmp_path)
    assert ctx.prompter.ask_multiline("Brief", initial="valor viejo", tmp_dir=tmp_path / "tmp") == "valor viejo"
    assert "¿Conservar el valor anterior?" in reader.prompts[-1]
    ctx, _, _ = stub_prompter(["n"], None, 30.0, monkeypatch, tmp_path)
    assert ctx.prompter.ask_multiline("Brief", initial="valor viejo", tmp_dir=tmp_path / "tmp") is None


def test_no_editor_is_opened_in_plain_mode_or_without_a_tty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, _, seen = stub_prompter(["hola", ".fin"], "NO", 0.2, monkeypatch, tmp_path)
    ctx.prompter.use_editor = False
    assert ctx.prompter.ask_multiline("Brief", tmp_dir=tmp_path / "tmp") == "hola"
    assert seen == []


def test_the_tui_builds_its_prompter_without_an_editor_when_plain(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.ui import cli
    from src.ui.tui import hub

    captured = {}
    monkeypatch.setattr(hub, "run_tui", lambda ctx: captured.setdefault("ctx", ctx) and 0)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    cli._run_tui(cli.build_parser().parse_args(["--plain"]))
    assert captured["ctx"].prompter.use_editor is False


def test_notepad_is_launched_as_notepad_exe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.ui import input as ui_input

    calls: list[list[str]] = []
    monkeypatch.setattr(
        ui_input.subprocess, "run", lambda command, check=False: calls.append(command) or type("R", (), {"returncode": 0})()
    )
    assert ui_input.run_editor("notepad", tmp_path / "x.md") == 0
    assert calls == [["notepad.exe", str(tmp_path / "x.md")]]
