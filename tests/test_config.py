"""Configuration is resolved at call time: CLI flag > env var > default."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.config import DEFAULT_MODEL, load_config, set_cli_overrides


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ARGSIM_HOME", "OPENCODE_MODEL", "ARGSIM_LLM_TIMEOUT", "ARGSIM_LOG_LEVEL"):
        monkeypatch.delenv(name, raising=False)
    config = load_config()
    assert config.model == DEFAULT_MODEL
    assert config.llm_timeout_s == 300.0
    assert config.server_timeout_s == 60.0
    assert config.log_level == "INFO"
    assert (config.data_root / "src").is_dir()


def test_environment_is_read_at_call_time(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("ARGSIM_HOME", str(tmp_path))
    monkeypatch.setenv("OPENCODE_MODEL", "x/y")
    monkeypatch.setenv("ARGSIM_LLM_TIMEOUT", "12.5")
    monkeypatch.setenv("ARGSIM_LOG_LEVEL", "debug")
    config = load_config()
    assert (config.data_root, config.model, config.llm_timeout_s, config.log_level) == (
        tmp_path, "x/y", 12.5, "DEBUG",
    )
    monkeypatch.setenv("OPENCODE_MODEL", "z/w")
    assert load_config().model == "z/w"


def test_invalid_timeout_falls_back_to_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARGSIM_LLM_TIMEOUT", "abc")
    assert load_config().llm_timeout_s == 300.0


def test_cli_overrides_beat_the_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("ARGSIM_HOME", str(tmp_path / "env"))
    explicit = load_config({"data_root": tmp_path / "flag", "model": "a/b"})
    assert explicit.data_root == tmp_path / "flag" and explicit.model == "a/b"
    set_cli_overrides({"data_root": str(tmp_path / "process")})
    assert load_config().data_root == tmp_path / "process"


def test_editor_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGSIM_EDITOR", raising=False)  # the suite sets it to "none"
    monkeypatch.setenv("EDITOR", "ed")
    monkeypatch.setenv("VISUAL", "vi")
    assert load_config().editor == "vi"
    monkeypatch.setenv("ARGSIM_EDITOR", "mine")
    assert load_config().editor == "mine"
