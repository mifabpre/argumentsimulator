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


# --- settings.json (Phase 10) -----------------------------------------------------------------------


def test_a_missing_settings_file_gives_the_defaults(tmp_path: Path) -> None:
    from src.config import UserSettings, load_settings, settings_path

    assert settings_path(tmp_path) == tmp_path / "settings.json"
    assert load_settings(tmp_path) == UserSettings()
    assert UserSettings().schema_version == 1


def test_a_damaged_settings_file_gives_the_defaults_and_a_log_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from src.config import UserSettings, load_settings

    (tmp_path / "settings.json").write_text("{not json", encoding="utf-8")
    with caplog.at_level("WARNING"):
        assert load_settings(tmp_path) == UserSettings()
    assert any("Damaged settings file" in record.getMessage() for record in caplog.records)
    (tmp_path / "settings.json").write_text('["a list"]', encoding="utf-8")
    assert load_settings(tmp_path) == UserSettings()


def test_unknown_settings_fields_survive_a_load_and_a_save(tmp_path: Path) -> None:
    import json

    from src.config import load_settings, save_settings

    (tmp_path / "settings.json").write_text(
        json.dumps({"schema_version": 1, "model": "a/b", "future_field": {"x": 1}}), encoding="utf-8"
    )
    settings = load_settings(tmp_path)
    assert settings.model == "a/b"
    settings.editor = "myedit"
    save_settings(tmp_path, settings)
    saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert saved["future_field"] == {"x": 1} and saved["editor"] == "myedit" and saved["model"] == "a/b"


def test_the_settings_file_sits_between_the_environment_and_the_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from src.config import UserSettings, save_settings

    monkeypatch.setenv("ARGSIM_HOME", str(tmp_path))
    monkeypatch.delenv("OPENCODE_MODEL", raising=False)
    save_settings(tmp_path, UserSettings(model="file/model"))
    assert load_config().model == "file/model"  # file > default
    monkeypatch.setenv("OPENCODE_MODEL", "env/model")
    assert load_config().model == "env/model"  # env > file
    assert load_config({"model": "flag/model"}).model == "flag/model"  # flag > env
    # The file is read at call time.
    save_settings(tmp_path, UserSettings(model="later/model"))
    monkeypatch.delenv("OPENCODE_MODEL")
    assert load_config().model == "later/model"


def test_editor_order_is_env_then_settings_then_visual_then_editor(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from src.config import UserSettings, save_settings

    monkeypatch.setenv("ARGSIM_HOME", str(tmp_path))
    monkeypatch.delenv("ARGSIM_EDITOR")  # the suite sets it to "none"
    monkeypatch.setenv("EDITOR", "from-editor")
    assert load_config().editor == "from-editor"
    monkeypatch.setenv("VISUAL", "from-visual")
    assert load_config().editor == "from-visual"
    save_settings(tmp_path, UserSettings(editor="from-settings"))
    assert load_config().editor == "from-settings"
    monkeypatch.setenv("ARGSIM_EDITOR", "from-env")
    assert load_config().editor == "from-env"
    assert load_config({"editor": "from-flag"}).editor == "from-flag"
    monkeypatch.setenv("ARGSIM_EDITOR", "none")
    assert load_config().editor == "none"
