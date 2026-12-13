"""The launchers are read as text only: no test runs ``uv``, a launcher or a real editor."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BAT = ROOT / "Simulador.bat"
UNIX = [ROOT / "Simulador.command", ROOT / "simulador.sh"]
ALL = [BAT, *UNIX]

NO_UV = "Falta una herramienta del programa (uv). Pide ayuda a quien te lo instaló."
FAILED = "El programa no pudo arrancar. Pide ayuda a quien te lo instaló."


@pytest.mark.parametrize("path", ALL, ids=lambda p: p.name)
def test_each_launcher_calls_uv_once_in_its_own_environment(path: Path) -> None:
    text = path.read_bytes().decode("utf-8")
    assert len(re.findall(r"\buv run --frozen simulador\b", text)) == 1
    assert "UV_PROJECT_ENVIRONMENT=.venv-simulador" in text
    assert "%~dp0" in text or 'dirname "$0"' in text


@pytest.mark.parametrize("path", ALL, ids=lambda p: p.name)
def test_each_launcher_shows_the_plain_messages_and_waits_for_a_key(path: Path) -> None:
    text = path.read_bytes().decode("utf-8")
    assert NO_UV in text and FAILED in text
    assert ("pause" in text) or ("read " in text)


@pytest.mark.parametrize("path", ALL, ids=lambda p: p.name)
def test_launchers_hold_no_launch_logic(path: Path) -> None:
    text = path.read_bytes().decode("utf-8").lower()
    for forbidden in ("python", "pip", ".venv\\"):
        assert forbidden not in text
    assert ".venv " not in text and ".venv/" not in text  # only .venv-simulador
    for forbidden in ("curl", "irm ", "install.sh", "uv sync", "uv lock", "uv pip"):
        assert forbidden not in text


def test_the_windows_launcher_has_crlf_and_utf8_console() -> None:
    data = BAT.read_bytes()
    assert b"chcp 65001" in data
    assert data.count(b"\r\n") == data.count(b"\n")  # every line end is CRLF


@pytest.mark.parametrize("path", UNIX, ids=lambda p: p.name)
def test_the_unix_launchers_have_lf_and_a_shell_shebang(path: Path) -> None:
    data = path.read_bytes()
    assert b"\r" not in data
    assert data.startswith(b"#!/bin/sh\n")
    assert b'cd "$(dirname "$0")"' in data and b'"$@"' in data


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not available")
def test_the_unix_launchers_are_executable_in_the_git_index() -> None:
    result = subprocess.run(
        ["git", "ls-files", "-s", "Simulador.command", "simulador.sh"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    if result.returncode != 0 or not result.stdout.strip():
        pytest.skip("not a git checkout")
    modes = {line.split()[-1]: line.split()[0] for line in result.stdout.splitlines()}
    assert modes == {"Simulador.command": "100755", "simulador.sh": "100755"}
