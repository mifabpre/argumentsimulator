"""CLI hardening: path traversal, bounded counts, replay paths, hub interrupts."""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from src.main import main


def feed_input(monkeypatch: pytest.MonkeyPatch, answers: list[Any]) -> Iterator[Any]:
    """Patch ``input`` to return/raise the given answers in order."""
    iterator = iter(answers)

    def fake_input(*_args: Any) -> str:
        value = next(iterator)
        if isinstance(value, BaseException) or (isinstance(value, type) and issubclass(value, BaseException)):
            raise value
        return value

    monkeypatch.setattr("builtins.input", fake_input)
    return iterator


def forbid_input(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: Any) -> str:
        raise AssertionError("input() must not be reached for an invalid argument")

    monkeypatch.setattr("builtins.input", fail)


# --- path traversal ---------------------------------------------------------

TRAVERSAL = [
    ["situation", "show", "--name", "../../etc"],
    ["situation", "show", "--name", "..\\..\\etc"],
    ["situation", "init", "--name", "..\\x"],
    ["situation", "init", "--name", "../x"],
    ["situation", "edit", "--name", "../x"],
    ["cast", "edit", "--slug", "../x"],
    ["briefing", "build", "--situation", "s", "--agents", "../x"],
    ["briefing", "build", "--situation", "../s"],
    ["briefing", "show", "--situation", "../s"],
    ["situation", "private", "edit", "--situation", "s", "--agent", "../x"],
    ["situation", "private", "edit", "--situation", "../s", "--agent", "x"],
    ["debate", "--situation", "../s"],
    ["transcript", "show", "--situation", "..\\s"],
]


@pytest.mark.parametrize("argv", TRAVERSAL, ids=[" ".join(a) for a in TRAVERSAL])
def test_traversal_arguments_exit_1_and_touch_nothing(
    argv: list[str],
    data_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    secret = data_root / "x.json"
    secret.write_text('{"slug": "x", "name": "SECRETO", "archetype": "a"}', encoding="utf-8")
    forbid_input(monkeypatch)
    before = sorted(p.relative_to(data_root.parent).as_posix() for p in data_root.parent.rglob("*"))

    assert main(argv) == 1

    out = capsys.readouterr().out
    assert "no válido" in out
    assert "SECRETO" not in out
    after = sorted(
        p.relative_to(data_root.parent).as_posix()
        for p in data_root.parent.rglob("*")
        if "logs" not in p.parts
    )
    assert after == [b for b in before if "logs" not in b.split("/")]


# --- replay path ------------------------------------------------------------


def test_replay_outside_the_data_root_is_refused_without_reading(
    data_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    outside = tmp_path / "outside.json"
    outside.write_text("CONTENIDO-FUERA", encoding="utf-8")

    def spy(*_args: Any) -> None:
        raise AssertionError("the file must not be read")

    monkeypatch.setattr("src.storage.debates.DebateStore.load_legacy", spy)
    assert main(["debate", "--situation", "s", "--replay", str(outside)]) == 1
    out = capsys.readouterr().out
    assert "Solo se pueden reproducir" in out and "CONTENIDO-FUERA" not in out


@pytest.mark.skipif(not Path(r"C:\Windows\win.ini").exists(), reason="Windows only")
def test_replay_of_win_ini_is_refused(
    data_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("src.storage.debates.DebateStore.load_legacy", lambda *_a: pytest.fail("file was read"))
    assert main(["debate", "--situation", "s", "--replay", r"C:\Windows\win.ini"]) == 1
    assert "Solo se pueden reproducir" in capsys.readouterr().out


def test_replay_inside_debates_works(
    data_root: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = data_root / "debates" / "legacy_20260101T000000Z.json"
    shutil.copy(fixtures_dir / "debate_v1.json", target)
    assert main(["debate", "--situation", "legacy", "--replay", str(target)]) == 0
    assert "Transcripcion antigua" in capsys.readouterr().out
    # a bare file name is looked up inside debates/
    assert main(["debate", "--situation", "legacy", "--replay", target.name]) == 0


def test_replay_inside_a_situation_debates_folder_works(
    data_root: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = data_root / "situations" / "s" / "debates"
    folder.mkdir(parents=True)
    target = folder / "x.json"
    shutil.copy(fixtures_dir / "debate_v1.json", target)
    assert main(["debate", "--situation", "s", "--replay", str(target)]) == 0


def test_replay_of_a_missing_file_inside_debates_says_so(
    data_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["debate", "--situation", "s", "--replay", str(data_root / "debates" / "no.json")]) == 1
    assert "replay" in capsys.readouterr().out


def test_replay_of_a_corrupt_file_is_reported(
    data_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = data_root / "debates" / "bad.json"
    target.write_text("{no json", encoding="utf-8")
    assert main(["debate", "--situation", "s", "--replay", str(target)]) == 1
    assert "no es una transcripción válida" in capsys.readouterr().out


def test_other_file_not_found_errors_are_not_reported_as_a_replay_problem(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: Any, **_k: Any) -> int:
        raise FileNotFoundError("otra cosa")

    monkeypatch.setattr("src.services.debates.prepare_debate", boom)
    with pytest.raises(FileNotFoundError):
        main(["debate", "--situation", "s"])


# --- --count ----------------------------------------------------------------


@pytest.mark.parametrize("count", ["0", "99", "-1", "abc", "13"])
def test_cast_generate_rejects_a_bad_count_with_exit_2(
    count: str, data_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["cast", "generate", "--count", count])
    assert exc.value.code == 2
    assert "--count" in capsys.readouterr().err






# --- manual persona creation -------------------------------------------------


def test_cast_create_reasks_an_invalid_persuasibility(
    data_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    feed_input(
        monkeypatch,
        ["Nueva", "Nueva Persona", "arquetipo", "", "abc", "11", "7", "", "", "", "", "", "", ""],
    )
    assert main(["cast", "create"]) == 0
    saved = json.loads((data_root / "cast" / "nueva.json").read_text(encoding="utf-8"))
    assert saved["persuasibility"] == 7
    assert capsys.readouterr().out.count("entre 0 y 10") == 2


def test_cast_create_rejects_a_path_like_slug(
    data_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    feed_input(monkeypatch, ["../evil"])
    assert main(["cast", "create"]) == 1
    assert "no válido" in capsys.readouterr().out
    assert not (data_root.parent / "evil.json").exists()


# --- situation init ----------------------------------------------------------


def test_situation_init_slugifies_the_name(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    feed_input(monkeypatch, ["Brief", "EOF", "Álvaro, pepe", "secreto a", "EOF", "secreto p", "EOF"])
    assert main(["situation", "init", "--name", "Mi Situación"]) == 0
    folder = data_root / "situations" / "mi-situacion"
    assert (folder / "brief.md").read_text(encoding="utf-8") == "Brief\n"
    assert sorted(p.name for p in (folder / "private").iterdir()) == ["alvaro.md", "pepe.md"]


def test_situation_init_asks_before_overwriting(
    data_root: Path, make_situation: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = make_situation("s")
    feed_input(monkeypatch, ["n"])
    assert main(["situation", "init", "--name", "s"]) == 1
    assert (folder / "brief.md").read_text(encoding="utf-8") == "Brief compartido.\n"

    feed_input(monkeypatch, ["s", "Nuevo brief", "EOF", "alvaro", "x", "EOF"])
    assert main(["situation", "init", "--name", "s"]) == 0
    assert (folder / "brief.md").read_text(encoding="utf-8") == "Nuevo brief\n"


def test_cancelled_init_does_not_leave_an_empty_folder(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    feed_input(monkeypatch, ["", EOFError])  # empty brief
    assert main(["situation", "init", "--name", "vacia"]) == 1
    assert not (data_root / "situations" / "vacia").exists()


# --- global flags --------------------------------------------------------------


def test_data_root_flag_redirects_every_path(
    data_root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = tmp_path / "other"
    (other / "situations" / "zeta").mkdir(parents=True)
    (data_root / "situations" / "alfa").mkdir()
    assert main(["--data-root", str(other), "situation", "list"]) == 0
    out = capsys.readouterr().out
    assert "zeta" in out and "alfa" not in out
    assert (other / "logs" / "argsim.log").exists()


# --- hub interrupts --------------------------------------------------------------
















# --- stdio -----------------------------------------------------------------------


def test_stdin_stdout_and_stderr_are_all_reconfigured_to_utf8(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.ui.cli import _stdio_utf8

    calls: list[tuple[str, dict[str, Any]]] = []

    class Stream:
        def __init__(self, name: str):
            self.name = name

        def reconfigure(self, **kwargs: Any) -> None:
            calls.append((self.name, kwargs))

    monkeypatch.setattr(sys, "stdin", Stream("stdin"))
    monkeypatch.setattr(sys, "stdout", Stream("stdout"))
    monkeypatch.setattr(sys, "stderr", Stream("stderr"))
    _stdio_utf8()
    assert {name for name, _ in calls} == {"stdin", "stdout", "stderr"}
    assert all(kwargs["encoding"] == "utf-8" for _, kwargs in calls)
