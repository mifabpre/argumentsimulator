"""Platform differences, table-driven: the three systems run on any machine."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.platform_support import default_editor, open_folder_command, system_name


def found(*names: str):
    return lambda name: f"/bin/{name}" if name in names else None


@pytest.mark.parametrize(
    ("platform", "expected"),
    [("win32", "windows"), ("cygwin", "windows"), ("darwin", "macos"), ("linux", "linux"), ("freebsd14", "other")],
)
def test_system_name(platform: str, expected: str) -> None:
    assert system_name(platform) == expected


def test_default_editor_on_windows_is_notepad_and_waits() -> None:
    editor = default_editor("windows", {}, found())
    assert editor is not None
    assert (editor.argv, editor.waits, editor.label_es) == (["notepad.exe"], True, "el Bloc de notas")


def test_default_editor_on_macos_uses_open_e_and_does_not_wait() -> None:
    editor = default_editor("macos", {}, found("open"))
    assert editor is not None
    assert (editor.argv, editor.waits, editor.label_es) == (["open", "-e"], False, "TextEdit")
    assert default_editor("macos", {}, found()) is None


@pytest.mark.parametrize("variable", ["DISPLAY", "WAYLAND_DISPLAY"])
def test_default_editor_on_linux_needs_a_display_and_xdg_open(variable: str) -> None:
    editor = default_editor("linux", {variable: ":0"}, found("xdg-open"))
    assert editor is not None
    assert (editor.argv, editor.waits, editor.label_es) == (["xdg-open"], False, "el editor de textos")
    assert default_editor("linux", {}, found("xdg-open")) is None  # no graphical session
    assert default_editor("linux", {variable: ":0"}, found()) is None  # no xdg-open


def test_default_editor_for_another_system_is_none() -> None:
    assert default_editor("other", {"DISPLAY": ":0"}, found("open", "xdg-open")) is None


@pytest.mark.parametrize(
    ("system", "program"), [("windows", "explorer"), ("macos", "open"), ("linux", "xdg-open")]
)
def test_open_folder_command(system: str, program: str) -> None:
    path = Path("some") / "folder"
    assert open_folder_command(system, path, found(program)) == [program, str(path)]  # type: ignore[arg-type]
    assert open_folder_command(system, path, found()) is None  # type: ignore[arg-type]


def test_open_folder_command_for_another_system_is_none() -> None:
    assert open_folder_command("other", "x", found("open", "xdg-open", "explorer")) is None
