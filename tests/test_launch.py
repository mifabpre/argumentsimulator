"""``launch.main``: the plain crash message, the log and the exit codes. No real UV, no network."""

from __future__ import annotations

from pathlib import Path

import pytest

from src import launch, logging_setup
from src.config import load_config
from src.logging_setup import configure_logging
from src.ui import cli, crash


def boom(argv=None):
    raise RuntimeError("secret technical detail")


def test_a_crash_shows_the_plain_message_logs_the_traceback_and_waits_for_enter(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    log_path = configure_logging(load_config())
    monkeypatch.setattr(cli, "main", boom)
    monkeypatch.setattr(crash, "has_tty", lambda: True)
    prompts: list[str] = []
    monkeypatch.setattr("builtins.input", lambda prompt="": prompts.append(prompt) or "")
    assert launch.main([]) == 0
    out = capsys.readouterr().out
    assert "Algo salió mal y el programa se cerró." in out
    assert "Lo que ya estaba guardado se conserva. Pide ayuda a quien te lo instaló." in out
    assert "secret technical detail" not in out and "Traceback" not in out
    assert len(prompts) == 1 and "Pulsa Enter para cerrar esta ventana" in prompts[0]
    logging_setup.reset_logging()
    text = log_path.read_text(encoding="utf-8")
    assert "RuntimeError: secret technical detail" in text and "Traceback" in text


def test_a_crash_without_a_tty_does_not_wait(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(cli, "main", boom)
    monkeypatch.setattr(crash, "has_tty", lambda: False)

    def no_input(prompt: str = "") -> str:
        raise AssertionError("must not wait without a console")

    monkeypatch.setattr("builtins.input", no_input)
    assert launch.main([]) == 0
    assert "Algo salió mal" in capsys.readouterr().out


def test_a_crash_before_logging_is_set_up_writes_a_crash_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data_root = tmp_path / "autodata"  # the conftest ARGSIM_HOME
    monkeypatch.setattr(cli, "main", boom)
    monkeypatch.setattr(crash, "has_tty", lambda: False)
    assert not logging_setup.is_configured()
    assert launch.main([]) == 0
    files = list((data_root / "logs").glob("crash-*.txt"))
    assert len(files) == 1
    assert "RuntimeError: secret technical detail" in files[0].read_text(encoding="utf-8")


def test_no_arguments_returns_zero_after_ctrl_c_and_after_a_normal_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "main", lambda argv=None: 130)
    assert launch.main([]) == 0
    monkeypatch.setattr(cli, "main", lambda argv=None: 0)
    assert launch.main([]) == 0

    def interrupted(argv=None):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "main", interrupted)
    assert launch.main([]) == 0


def test_with_arguments_the_cli_code_is_returned_and_the_arguments_are_forwarded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(cli, "main", lambda argv=None: seen.append(argv) or 7)
    assert launch.main(["situation", "list"]) == 7
    assert seen == [["situation", "list"]]
    monkeypatch.setattr(cli, "main", lambda argv=None: 130)
    assert launch.main(["situation", "list"]) == 130


def test_argv_none_reads_the_process_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(cli, "main", lambda argv=None: seen.append(argv) or 0)
    monkeypatch.setattr("sys.argv", ["simulador", "--plain"])
    assert launch.main() == 0
    assert seen == [["--plain"]]
