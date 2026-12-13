"""CLI surface: --help for every command, plain mode without a TTY, wording audit, shims."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from src.llm.fake import FakeRuntime
from src.services import briefing as briefing_service
from src.ui.cli import build_parser, main

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"


def command_paths(parser: argparse.ArgumentParser, prefix: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    paths: list[tuple[str, ...]] = []
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                paths.append((*prefix, name))
                paths.extend(command_paths(sub, (*prefix, name)))
    return paths


def test_every_command_has_a_help_that_exits_0(capsys: pytest.CaptureFixture[str]) -> None:
    paths = command_paths(build_parser())
    assert ("situation", "status") in paths and ("debate", "replay") in paths and ("migrate",) in paths
    assert len(paths) >= 30
    for path in paths:
        with pytest.raises(SystemExit) as exc:
            main([*path, "--help"])
        assert exc.value.code == 0, path
    assert "usage:" in capsys.readouterr().out


def test_top_level_help_mentions_plain_and_the_five_steps(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--help"])
    out = capsys.readouterr().out
    assert "--plain" in out and "--data-root" in out and "moderador" in out


# --- plain mode without a TTY -------------------------------------------------------------------------


def run_cli(root: Path, *argv: str, stdin: str | None = None, timeout: int = 90) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "ARGSIM_EDITOR": "none", "PYTHONUTF8": "1"}
    return subprocess.run(
        [sys.executable, "-m", "src", "--data-root", str(root), *argv],
        cwd=ROOT, env=env, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
        capture_output=True, text=True, encoding="utf-8", timeout=timeout, check=False,
    )


@pytest.fixture
def ready_root(data_root: Path, make_v2: Any) -> Path:
    make_v2("s")
    reply = json.dumps({"opinion": "Opinión.", "initial_stance": "a favor", "initial_confidence": 60})
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [reply, reply]}))
    return data_root


def test_plain_mode_runs_a_fake_debate_to_completion_with_stdin_closed(ready_root: Path) -> None:
    done = run_cli(ready_root, "--plain", "debate", "run", "--situation", "s", "--fake", "--yes", "--max-rounds", "1")
    assert done.returncode == 0, done.stderr
    assert "RESULTADO" in done.stdout and "Debate completado" in done.stdout
    record = json.loads(next((ready_root / "situations" / "s" / "debates").glob("*.json")).read_text(encoding="utf-8"))
    assert record["status"] == "completed"
    # The demo agents ask to end on their 5th turn: every discussion shows exactly 5 turns each.
    per_agent: dict[tuple[str, str], int] = {}
    for turn in record["turns"]:
        key = (turn["discussion_id"], turn["agent"])
        per_agent[key] = per_agent.get(key, 0) + 1
    assert per_agent and set(per_agent.values()) == {5}
    assert {d["end_reason"] for d in record["discussions"]} == {"agreement"}


def test_early_end_floor_is_a_cli_option(ready_root: Path) -> None:
    done = run_cli(
        ready_root, "--plain", "debate", "run", "--situation", "s", "--fake", "--yes",
        "--max-rounds", "1", "--early-end-after", "7",
    )
    assert done.returncode == 0, done.stderr
    record = json.loads(next((ready_root / "situations" / "s" / "debates").glob("*.json")).read_text(encoding="utf-8"))
    assert record["config"]["min_turns_before_early_end"] == 7


def test_no_arguments_without_a_tty_opens_the_plain_start_screen(ready_root: Path) -> None:
    done = run_cli(ready_root, stdin="1\nb\nq\n")
    assert done.returncode == 0, done.stderr
    assert "Lo siguiente" in done.stdout and "¿Qué quieres hacer?" in done.stdout
    assert "\x1b[" not in done.stdout  # no ANSI escape codes in plain mode


def test_the_workspace_status_command_works_in_plain_mode(ready_root: Path) -> None:
    done = run_cli(ready_root, "--plain", "situation", "status", "--name", "s")
    assert done.returncode == 0 and done.stdout.count("Siguiente paso sugerido") == 1


# --- wording and structure ----------------------------------------------------------------------------


def audited_files() -> list[Path]:
    return [*sorted((SRC / "ui").rglob("*.py")), SRC / "llm" / "prompts.py", SRC / "services" / "workspace.py"]


@pytest.mark.parametrize("path", audited_files(), ids=lambda p: str(p.relative_to(SRC)))
def test_wording_has_no_english_tags_and_one_vocabulary(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    for tag in ("[ready]", "[saved]", "[replay]", "[interrupt]", "[usage]", "[error]", "[hub]"):
        assert tag not in text, f"{tag} in {path.name}"
    assert not re.search(r"orquestador", text, re.IGNORECASE)
    assert not re.search(r"\breparto\b", text, re.IGNORECASE)


def test_errors_are_prefixed_with_error() -> None:
    from src import ui

    assert ui.error("algo").endswith("algo") and "Error:" in ui.error("algo")


def test_the_old_hub_and_ui_modules_are_gone_and_main_is_a_shim() -> None:
    assert not (SRC / "hub.py").exists() and not (SRC / "ui.py").exists()
    shim = (SRC / "main.py").read_text(encoding="utf-8")
    assert len([line for line in shim.splitlines() if line.strip()]) <= 8 and "ui.cli" in shim
    assert "ui.cli" in (ROOT / "main.py").read_text(encoding="utf-8")


# --- the plain words of the screens (Phase 12) ---------------------------------------------------------------

# The live debate command line has its own phase (a Spanish key bar); every other screen file is checked.
_TUI_FILES = [p for p in sorted((SRC / "ui" / "tui").glob("*.py")) if p.name != "debate_screen.py"]


def _sentences(path: Path) -> list[str]:
    """The string constants of a module that read as screen text: no docstrings, no keys, no log lines."""
    import ast

    tree = ast.parse(path.read_text(encoding="utf-8"))
    skipped: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                skipped.add(id(first.value))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in {"debug", "info", "warning", "error", "exception", "require_model"}:
                skipped.update(id(sub) for sub in ast.walk(node))  # a log line, not screen text
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skipped and " " in node.value
    ]


@pytest.mark.parametrize("path", _TUI_FILES, ids=lambda p: p.name)
def test_screen_text_uses_the_plain_words_of_the_glossary(path: Path) -> None:
    banned = re.compile(r"\b(agentes?|participantes?|elenco|briefings?|situaci[oó]n(?:es)?)\b", re.IGNORECASE)
    offenders = [text for text in _sentences(path) if banned.search(text)]
    assert offenders == []


def test_no_screen_text_promises_a_time_estimate_or_talks_about_a_code() -> None:
    files = [*_TUI_FILES, SRC / "ui" / "texts.py", SRC / "ui" / "input.py", SRC / "ui" / "progress.py"]
    offenders: list[str] = []
    for path in files:
        for text in _sentences(path):
            if re.search(r"\d+ minutos?", text) or re.search(r"\bc[oó]digo\b", text, re.IGNORECASE):
                offenders.append(f"{path.name}: {text}")
    assert offenders == []
