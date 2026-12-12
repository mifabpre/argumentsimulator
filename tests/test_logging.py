"""File logging and the opencode adapter's logging."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest

from src.config import AppConfig
from src.llm.opencode_adapter import OpencodeError, OpencodeRuntime
from src.logging_setup import LOGGER_NAME, configure_logging, reset_logging


def _file_handlers() -> list[logging.Handler]:
    return [h for h in logging.getLogger(LOGGER_NAME).handlers if getattr(h, "_argsim_handler", False)]


def test_configure_logging_writes_to_the_data_root_log_file(tmp_path: Path) -> None:
    log_path = configure_logging(AppConfig(data_root=tmp_path, log_level="DEBUG"))
    assert log_path == (tmp_path / "logs" / "argsim.log").resolve()
    logging.getLogger("src.demo").debug("hola desde el test")
    for handler in _file_handlers():
        handler.flush()
    assert "hola desde el test" in log_path.read_text(encoding="utf-8")


def test_no_log_line_goes_to_stdout_or_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(AppConfig(data_root=tmp_path, log_level="DEBUG"))
    logging.getLogger("src.demo").warning("solo al archivo")
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""


def test_configure_logging_is_idempotent(tmp_path: Path) -> None:
    config = AppConfig(data_root=tmp_path)
    configure_logging(config)
    configure_logging(config)
    assert len(_file_handlers()) == 1
    reset_logging()
    assert _file_handlers() == []


def test_log_level_is_applied(tmp_path: Path) -> None:
    configure_logging(AppConfig(data_root=tmp_path, log_level="WARNING"))
    assert logging.getLogger(LOGGER_NAME).level == logging.WARNING
    configure_logging(AppConfig(data_root=tmp_path, log_level="nonsense"))
    assert logging.getLogger(LOGGER_NAME).level == logging.INFO


class _RawSession:
    def __init__(self, reply: Any = None, error: Exception | None = None):
        self.reply, self.error = reply, error

    def prompt(self, text: str, **kwargs: Any) -> Any:
        if self.error:
            raise self.error
        return self.reply


def _runtime() -> OpencodeRuntime:
    runtime = OpencodeRuntime("opencode/test-model", AppConfig(llm_timeout_s=5.0))
    runtime._ai = object()  # pretend the server is started: send() will not start one
    return runtime


def test_adapter_logs_each_call_with_its_duration_at_debug(caplog: pytest.LogCaptureFixture) -> None:
    runtime = _runtime()
    reply = {"content": [{"type": "text", "text": "respuesta"}]}
    with caplog.at_level(logging.DEBUG, logger="src.llm.opencode_adapter"):
        assert runtime.send(_RawSession(reply), "hola", label="alvaro") == "respuesta"
    records = [r for r in caplog.records if r.levelno == logging.DEBUG]
    assert records and "duration=" in records[0].getMessage() and "alvaro" in records[0].getMessage()


def test_adapter_logs_failures_at_warning(caplog: pytest.LogCaptureFixture) -> None:
    runtime = _runtime()
    with caplog.at_level(logging.DEBUG, logger="src.llm.opencode_adapter"):
        with pytest.raises(OpencodeError):
            runtime.send(_RawSession(error=TimeoutError("lento")), "hola", label="pepe")
        with pytest.raises(OpencodeError):
            runtime.send(_RawSession(reply={"content": []}), "hola", label="pepe")
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 2
    assert "lento" in warnings[0].getMessage()
    assert "empty reply" in warnings[1].getMessage()


def test_adapter_uses_the_configured_timeout() -> None:
    seen: dict[str, Any] = {}

    class Raw:
        def prompt(self, text: str, **kwargs: Any) -> Any:
            seen.update(kwargs)
            return {"content": [{"type": "text", "text": "ok"}]}

    _runtime().send(Raw(), "x")
    assert seen["poll_timeout"] == 5.0


def test_sdk_retries_are_disabled_when_the_attribute_exists() -> None:
    class Client:
        _max_retries = 2

    class Ai:
        client = Client()

    runtime = _runtime()
    runtime._ai = Ai()
    runtime._disable_sdk_retries()
    assert Ai.client._max_retries == 0
    runtime._ai = object()
    runtime._disable_sdk_retries()  # no attribute: must not raise
