"""Only ImportError is tolerated when importing the opencode SDK."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

SCRIPT = """
import sys, types
sys.path.insert(0, sys.argv[2])
if sys.argv[1] == "broken":
    class Broken(types.ModuleType):
        def __getattr__(self, name):
            raise RuntimeError("kaput")
    sys.modules["opencode"] = Broken("opencode")
else:
    sys.modules["opencode"] = None  # makes `import opencode` raise ImportError
try:
    import src.llm.opencode_adapter as client
except RuntimeError as exc:
    print("RAISED", exc)
else:
    print("IMPORTED", client.Opencode)
    try:
        client.OpencodeRuntime().start()
    except client.OpencodeError as exc:
        print("MESSAGE", exc)
"""


def _run(mode: str) -> str:
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, mode, str(REPO_ROOT)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_a_non_import_error_propagates() -> None:
    assert "RAISED kaput" in _run("broken")


def test_an_import_error_gives_the_friendly_message_at_start() -> None:
    out = _run("missing")
    assert "IMPORTED None" in out
    assert "Falta un componente del programa (opencode-py)" in out and "LEEME.txt" in out
