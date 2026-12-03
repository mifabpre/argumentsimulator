"""Harness checks: the package is runnable and the suite is executable."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_src_main_exposes_main() -> None:
    import src.main

    assert callable(src.main.main)


def test_python_dash_m_src_help_exits_zero() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "src", "--help"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert "usage" in result.stdout.lower()
