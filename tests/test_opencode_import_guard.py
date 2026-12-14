"""The adapter needs no Python SDK: only the ``opencode`` program, and its absence is explained."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

SCRIPT = """
import sys
sys.path.insert(0, sys.argv[1])
sys.modules["opencode"] = None  # an installed or missing Python package must not matter
import src.llm.opencode_adapter as client
client.find_opencode = lambda *a, **k: None  # the program is not installed
try:
    client.OpencodeRuntime().start()
except client.OpencodeError as exc:
    print("CODE", exc.code)
    print("MESSAGE", exc)
"""


def test_a_missing_program_gives_the_friendly_message_at_start() -> None:
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(REPO_ROOT)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert result.returncode == 0, result.stderr
    assert "CODE llm_sdk_missing" in result.stdout
    assert "Falta un componente del programa (opencode)" in result.stdout and "LEEME.txt" in result.stdout
