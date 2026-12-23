"""Operating-system differences in one place.

Every function is pure: the system name, the environment and the ``which`` lookup are
arguments, so the tests can run the three systems on any machine.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

SystemName = Literal["windows", "macos", "linux", "other"]
Which = Callable[[str], str | None]


@dataclass(frozen=True)
class EditorCommand:
    """A text editor. ``argv`` is the command without the file; the file path goes last."""

    argv: list[str] = field(default_factory=list)
    waits: bool = True  # False: the command returns at once, so the user must say when the text is saved
    label_es: str = "el editor"


def system_name(platform: str | None = None) -> SystemName:
    """The system, from ``sys.platform`` (or the given platform string)."""
    value = (sys.platform if platform is None else platform).lower()
    if value.startswith(("win", "cygwin", "msys")):
        return "windows"
    if value == "darwin":
        return "macos"
    if value.startswith("linux"):
        return "linux"
    return "other"


def default_editor(system: SystemName, env: Mapping[str, str], which: Which) -> EditorCommand | None:
    """The graphical text editor of the system, or ``None`` (the ``.fin`` block is the fallback)."""
    if system == "windows":
        return EditorCommand(argv=["notepad.exe"], waits=True, label_es="el Bloc de notas")
    if system == "macos" and which("open"):
        return EditorCommand(argv=["open", "-e"], waits=False, label_es="TextEdit")
    if system == "linux" and (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")) and which("xdg-open"):
        return EditorCommand(argv=["xdg-open"], waits=False, label_es="el editor de textos")
    return None


def open_folder_command(system: SystemName, path: Path | str, which: Which) -> list[str] | None:
    """The command that opens ``path`` in the file manager, or ``None`` when it is not available."""
    program = {"windows": "explorer", "macos": "open", "linux": "xdg-open"}.get(system)
    if program is None or not which(program):
        return None
    return [program, str(path)]
