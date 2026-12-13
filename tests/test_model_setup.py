"""Phase 11: settings fields, start check, health monitor, setup assistant, friendly errors."""

from __future__ import annotations

import argparse
import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from src.config import DEFAULT_MODEL, UserSettings, load_config, load_settings, save_settings
from src.errors import AppError, LLMError
from src.llm import prompts
from src.llm.fake import FakeRuntime, demo_runtime
from src.llm.opencode_adapter import OpencodeError
from src.main import main
from src.services.model_check import HealthMonitor, ModelHealth, TrackedRuntime, check_model
from src.storage.paths import DataLayout
from src.storage.settings import SettingsStore
from src.ui.friendly import friendly
from src.ui.tui import setup_screen
from src.ui.tui.context import MODEL_DOWN_LINE, MODEL_NEEDED_QUESTION
from src.ui.tui.hub import run_tui, show_start
from src.ui.tui.setup_screen import needs_first_run, setup_assistant
from tests.tui_helpers import make_ctx, screen_text

HAS_PROGRAM = lambda name: "/bin/opencode"  # noqa: E731
NO_PROGRAM = lambda name: None  # noqa: E731


def _flat(text: str) -> str:
    """The text with each run of white space as one space (the console wraps long lines)."""
    return " ".join(text.split())


def failing(code: str, details: str = "raw technical text") -> FakeRuntime:
    return FakeRuntime({"one_shot": [OpencodeError("mensaje exacto", code=code, details=details)]})


def failed_health() -> HealthMonitor:
    return HealthMonitor(ModelHealth("failed", "call_failed", "x"))


# ------------------------------------------------------------------ settings storage


def test_a_partly_damaged_settings_file_keeps_its_valid_and_unknown_fields(tmp_path: Path) -> None:
    (tmp_path / "settings.json").write_text(
        json.dumps({"model": "a/b", "editor": 5, "future_field": {"x": 1}, "start_check": False}),
        encoding="utf-8",
    )
    settings = load_settings(tmp_path)
    assert settings.model == "a/b" and settings.start_check is False and settings.editor is None
    settings.setup_done_at = "2026-01-01T00:00:00+00:00"
    save_settings(tmp_path, settings)
    saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert saved["future_field"] == {"x": 1} and saved["model"] == "a/b" and saved["start_check"] is False
    assert saved["setup_done_at"].startswith("2026")


def test_settings_store_round_trips_and_a_missing_file_gives_the_defaults(tmp_path: Path) -> None:
    store = SettingsStore(DataLayout(tmp_path))
    settings = store.load()
    assert settings == UserSettings() and settings.start_check is True and needs_first_run(settings)
    settings.model = "p/m"
    store.save(settings)
    assert store.load().model == "p/m" and store.path == tmp_path / "settings.json"


# ------------------------------------------------------------------ check_model


def test_check_model_without_the_program_never_starts_a_runtime() -> None:
    def factory() -> Any:
        raise AssertionError("no runtime may start")

    health = check_model(factory, NO_PROGRAM)
    assert health.state == "failed" and health.reason == "no_program"


def test_check_model_makes_one_call_and_closes_the_runtime() -> None:
    runtime = FakeRuntime({"one_shot": ["ok"]})
    health = check_model(lambda: runtime, HAS_PROGRAM)
    assert health.state == "ok" and health.checked_at
    assert runtime.calls == [("one_shot", prompts.HEALTH_CHECK_PROMPT)] and runtime.closed


@pytest.mark.parametrize(
    ("code", "reason"),
    [("llm_start_failed", "start_failed"), ("llm_call_failed", "call_failed"), ("llm_empty_reply", "empty_reply")],
)
def test_check_model_maps_the_error_code_to_a_reason(code: str, reason: str) -> None:
    runtime = failing(code, "the raw text")
    health = check_model(lambda: runtime, HAS_PROGRAM)
    assert (health.state, health.reason, health.details) == ("failed", reason, "the raw text")
    assert runtime.closed


def test_check_model_treats_an_empty_text_as_a_failure() -> None:
    health = check_model(lambda: FakeRuntime({"one_shot": ["  "]}), HAS_PROGRAM)
    assert health.state == "failed" and health.reason == "empty_reply"


def test_the_demo_script_answers_the_health_prompt() -> None:
    assert demo_runtime().one_shot(prompts.HEALTH_CHECK_PROMPT) == "ok"


# ------------------------------------------------------------------ monitor


def test_the_monitor_checks_in_the_background_and_the_hub_never_waits(data_root: Path) -> None:
    release = threading.Event()
    runtime = FakeRuntime({"one_shot": ["ok"]}, latency=release)
    monitor = HealthMonitor()
    thread = monitor.start_background(lambda: runtime, HAS_PROGRAM)
    assert runtime.call_started.wait(5) and monitor.state().state == "unknown"
    ctx, _ = make_ctx(["q"])
    ctx.health = monitor
    assert run_tui(ctx) == 0  # the scripted q exits while the check still waits
    assert "Comprobando que la IA responde..." in screen_text(ctx)
    assert not release.is_set()
    release.set()
    thread.join(5)
    assert monitor.state().state == "ok"


def test_the_last_real_result_wins_and_state_is_a_copy() -> None:
    monitor = HealthMonitor()
    monitor.record_failure(OpencodeError("m", code="llm_empty_reply", details="d"))
    first = monitor.state()
    assert (first.state, first.reason, first.details) == ("failed", "empty_reply", "d")
    monitor.record_success()
    assert monitor.state().state == "ok" and first.state == "failed"
    monitor.mark_demo()
    monitor.record_failure(LLMError("x"))
    assert monitor.state().state == "demo"  # a demo session never turns into a failure


def test_a_tracked_runtime_updates_the_health_after_each_real_call() -> None:
    monitor = HealthMonitor()
    runtime = TrackedRuntime(FakeRuntime({"one_shot": [LLMError("x"), "ok"], "a": ["r"]}), monitor)
    with pytest.raises(LLMError):
        runtime.one_shot("p")
    assert monitor.state().state == "failed"
    runtime.one_shot("p")
    assert monitor.state().state == "ok"
    session = runtime.open_session("zz")
    with pytest.raises(LLMError):
        session.send("no script")
    assert monitor.state().state == "failed"


def test_context_runtime_tracks_the_health_only_when_there_is_a_monitor() -> None:
    ctx, _ = make_ctx(runtime=FakeRuntime({"one_shot": ["ok"]}))
    with ctx.runtime() as runtime:
        assert not isinstance(runtime, TrackedRuntime)
    ctx.health = HealthMonitor(ModelHealth("failed"))
    with ctx.runtime() as runtime:
        runtime.one_shot("p")
    assert ctx.health.state().state == "ok"


# ------------------------------------------------------------------ require_model and banners


def test_require_model_warns_only_when_failed_and_defaults_to_no() -> None:
    ctx, reader = make_ctx(["", "s"])
    assert ctx.require_model("x") is True and reader.prompts == []  # no monitor
    for state in ("unknown", "ok", "demo"):
        ctx.health = HealthMonitor(ModelHealth(state))  # type: ignore[arg-type]
        assert ctx.require_model("x") is True
    assert reader.prompts == []
    ctx.health = failed_health()
    assert ctx.require_model("x") is False  # Enter keeps the default No
    assert MODEL_NEEDED_QUESTION in reader.prompts[0]
    assert ctx.require_model("x") is True  # an explicit yes goes on


def test_propose_flow_warns_first_and_a_no_makes_no_model_call(data_root: Path) -> None:
    from src.ui.tui.cast_screen import propose_flow

    runtime = FakeRuntime({})
    ctx, reader = make_ctx(["n"], runtime=runtime)
    ctx.health = failed_health()
    assert propose_flow(ctx, None) is None
    assert len(reader.prompts) == 1 and "Pide ayuda a quien te lo instaló" in reader.prompts[0]
    assert runtime.calls == []
    for state in ("unknown", "ok"):
        ctx, reader = make_ctx([], runtime=runtime)
        ctx.health = HealthMonitor(ModelHealth(state))  # type: ignore[arg-type]
        propose_flow(ctx, None)  # the scripted input ends at once: an empty description cancels
        assert "Esto necesita la inteligencia artificial" not in reader.prompts[0]


def _call_generate(ctx: Any, slug: str) -> None:
    from src.ui.tui.cast_screen import generate_flow

    generate_flow(ctx, slug)


def _call_propose(ctx: Any, slug: str) -> None:
    from src.ui.tui.cast_screen import propose_flow

    propose_flow(ctx, slug)


def _call_interview(ctx: Any, slug: str) -> None:
    from src.ui.tui.cast_screen import interview_flow

    interview_flow(ctx, slug)


def _call_relations(ctx: Any, slug: str) -> None:
    from src.ui.tui.relations_screen import _propose

    _propose(ctx, slug, {}, None)  # type: ignore[arg-type]


def _call_build(ctx: Any, slug: str) -> None:
    from src.ui.tui.briefing_review import build_flow

    build_flow(ctx, slug)


def _call_rerun(ctx: Any, slug: str) -> None:
    from src.ui.tui.briefing_review import build_flow

    build_flow(ctx, slug, new_run=True)


def _call_regen(ctx: Any, slug: str) -> None:
    from src.ui.tui.briefing_review import _review_action

    _review_action(ctx, slug, "pepe", {}, "regen")


def _call_debate(ctx: Any, slug: str) -> None:
    from src.ui.tui.debate_screen import start_debate_flow

    start_debate_flow(ctx, slug)


@pytest.mark.parametrize(
    "call",
    [_call_generate, _call_propose, _call_interview, _call_relations, _call_build, _call_rerun,
     _call_regen, _call_debate],
)
def test_each_model_action_checks_the_model_before_its_first_question(
    call: Callable[[Any, str], None], data_root: Path, make_v2: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_tui_briefing_review import build

    make_v2("s")
    build()  # the regen action needs an existing briefing
    seen: list[str] = []
    ctx, reader = make_ctx([], runtime=FakeRuntime({}))
    monkeypatch.setattr(type(ctx), "require_model", lambda self, action: seen.append(action) or False)
    call(ctx, "s")
    assert len(seen) == 1 and reader.prompts == []


def test_the_interview_command_of_the_review_checks_the_model(
    data_root: Path, make_v2: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services import cast as cast_service
    from src.storage.personas import PersonaStore
    from src.ui.tui.cast_screen import review_persona

    make_v2("s")
    draft = dict(PersonaStore(cast_service.resolve_layout()).load("alvaro").raw)
    seen: list[str] = []
    ctx, reader = make_ctx(["entrevista", "q"])
    monkeypatch.setattr(type(ctx), "require_model", lambda self, action: seen.append(action) or False)
    assert review_persona(ctx, draft, existing=True) is False
    assert len(seen) == 1 and len(reader.prompts) == 2  # the field question, then back to it


def test_the_yellow_line_shows_on_each_screen_and_other_actions_run_without_a_warning(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    from src.ui.tui.briefing_review import briefing_screen
    from src.ui.tui.cast_screen import edit_flow
    from src.ui.tui.compare_screen import compare_flow
    from src.ui.tui.context import guarded
    from src.ui.tui.workspace import workspace_screen

    make_v2("s")
    ctx, _ = make_ctx(["q"])
    ctx.health = failed_health()
    run_tui(ctx)
    hub_text = screen_text(ctx)
    assert MODEL_DOWN_LINE in _flat(hub_text) and "Comprobando" not in hub_text

    ctx, _ = make_ctx(["b"])
    ctx.health = failed_health()
    workspace_screen(ctx, "s")
    assert MODEL_DOWN_LINE in _flat(screen_text(ctx))

    ctx, _ = make_ctx(["b"])
    ctx.health = failed_health()
    briefing_screen(ctx, "s")
    assert MODEL_DOWN_LINE in _flat(screen_text(ctx))

    ctx, reader = make_ctx(["b", "b"])
    ctx.health = failed_health()
    guarded(ctx, lambda: edit_flow(ctx, "s"))  # edit a persona
    guarded(ctx, lambda: compare_flow(ctx, "s"))  # compare (nothing to compare yet)
    assert len(reader.prompts) >= 1
    assert not any("Esto necesita la inteligencia" in p for p in reader.prompts)
    ok_ctx, _ = make_ctx(["q"])
    ok_ctx.health = HealthMonitor(ModelHealth("ok"))
    run_tui(ok_ctx)
    assert MODEL_DOWN_LINE not in _flat(screen_text(ok_ctx))


# ------------------------------------------------------------------ setup assistant


def test_first_run_needs_the_assistant_until_it_is_done_or_skipped() -> None:
    assert needs_first_run(UserSettings())
    assert not needs_first_run(UserSettings(setup_done_at="x"))
    assert not needs_first_run(UserSettings(setup_skipped_at="x"))


def test_skip_writes_setup_skipped_at(tmp_path: Path) -> None:
    store = SettingsStore(DataLayout(tmp_path))
    ctx, _ = make_ctx(["2"])
    assert setup_assistant(ctx, store, HAS_PROGRAM) is False
    assert "una sola vez" in screen_text(ctx)
    assert store.load().setup_skipped_at and not needs_first_run(store.load())


def test_ctrl_c_at_the_start_of_the_assistant_writes_nothing(tmp_path: Path) -> None:
    store = SettingsStore(DataLayout(tmp_path))
    ctx, _ = make_ctx([KeyboardInterrupt])
    assert setup_assistant(ctx, store, HAS_PROGRAM) is False
    assert not (tmp_path / "settings.json").exists()


def test_a_missing_program_stops_the_assistant_with_a_plain_text(tmp_path: Path) -> None:
    store = SettingsStore(DataLayout(tmp_path))
    ctx, _ = make_ctx(["1"])
    assert setup_assistant(ctx, store, NO_PROGRAM) is False
    assert "No encontré el programa opencode en este equipo" in screen_text(ctx)
    assert needs_first_run(store.load())


def test_a_successful_test_saves_the_model_and_the_done_mark(tmp_path: Path) -> None:
    store = SettingsStore(DataLayout(tmp_path))
    runtime = FakeRuntime({"one_shot": ["ok"]})
    ctx, _ = make_ctx(runtime=runtime)
    ctx.prompter._read = _typed(["1", "1", "2", "1"])  # now, keep model, already signed in, test
    assert setup_assistant(ctx, store, HAS_PROGRAM) is True
    text = screen_text(ctx)
    assert "Probando la conexión..." in text and "La conexión funciona. La IA respondió." in text
    saved = store.load()
    assert saved.model == DEFAULT_MODEL and saved.setup_done_at
    assert runtime.calls == [("one_shot", prompts.HEALTH_CHECK_PROMPT)]


def _typed(answers: list[str]) -> Callable[..., str]:
    queue = list(answers)

    def read(prompt: str, completions: Any = None) -> str:
        if not queue:
            raise EOFError
        return queue.pop(0)

    return read


def test_a_typed_model_must_look_like_provider_slash_model(tmp_path: Path) -> None:
    store = SettingsStore(DataLayout(tmp_path))
    ctx, _ = make_ctx(runtime=FakeRuntime({"one_shot": ["ok"]}))
    ctx.prompter._read = _typed(["1", "2", "sin barra", "prov/mod", "2", "1"])
    assert setup_assistant(ctx, store, HAS_PROGRAM) is True
    assert "proveedor/modelo" in screen_text(ctx)
    assert store.load().model == "prov/mod"


def test_a_failed_test_saves_no_done_mark_and_d_shows_the_details(tmp_path: Path) -> None:
    store = SettingsStore(DataLayout(tmp_path))
    ctx, _ = make_ctx(runtime=failing("llm_call_failed", "raw technical text"))
    # now, keep model, signed in, test, D for the details, then cancel
    ctx.prompter._read = _typed(["1", "1", "2", "1", "d", "3"])
    assert setup_assistant(ctx, store, HAS_PROGRAM) is False
    text = screen_text(ctx)
    assert "La IA no respondió a la prueba." in text and "raw technical text" in text
    assert not store.load().setup_done_at and not store.load().model  # the trial model is undone


def test_save_without_testing_makes_no_model_call(tmp_path: Path) -> None:
    store = SettingsStore(DataLayout(tmp_path))
    runtime = FakeRuntime({})
    ctx, _ = make_ctx(runtime=runtime)
    ctx.prompter._read = _typed(["1", "1", "2", "2"])
    assert setup_assistant(ctx, store, HAS_PROGRAM) is True
    assert runtime.calls == [] and store.load().setup_done_at


def test_the_sign_in_action_runs_opencode_auth_login(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(setup_screen.subprocess, "run", lambda cmd, **kw: calls.append(list(cmd)))
    store = SettingsStore(DataLayout(tmp_path))
    ctx, _ = make_ctx(runtime=FakeRuntime({}))
    ctx.prompter._read = _typed(["1", "1", "1", "2"])  # now, keep, sign in, save without test
    assert setup_assistant(ctx, store, HAS_PROGRAM) is True
    assert calls == [["/bin/opencode", "auth", "login"]]  # the path that which resolved (npm shims)


def test_the_saved_settings_hold_only_known_fields_and_no_secret(tmp_path: Path) -> None:
    store = SettingsStore(DataLayout(tmp_path))
    ctx, _ = make_ctx(runtime=FakeRuntime({"one_shot": ["ok"]}))
    ctx.prompter._read = _typed(["1", "1", "2", "1"])
    setup_assistant(ctx, store, HAS_PROGRAM)
    saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert set(saved) <= set(UserSettings.model_fields)
    assert not any(word in name for name in saved for word in ("key", "token", "secret"))


# ------------------------------------------------------------------ start path


def _start(
    monkeypatch: pytest.MonkeyPatch, *, tty: bool, plain: bool, demo: bool = False, assistant: Any = None
) -> dict[str, Any]:
    import sys

    from src.ui import cli
    from src.ui import input as ui_input
    from src.ui.tui import hub

    seen: dict[str, Any] = {"assistant": 0, "monitor": 0}
    monkeypatch.setattr(sys.stdin, "isatty", lambda: tty, raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: tty, raising=False)
    monkeypatch.setattr(ui_input, "make_tty_reader", lambda: (lambda prompt, completions=None: "q"))
    monkeypatch.setattr(hub, "run_tui", lambda ctx: seen.update(ctx=ctx) or 0)

    def fake_assistant(ctx: Any, *a: Any, **k: Any) -> None:
        seen.update(assistant=seen["assistant"] + 1)
        if assistant is not None:
            assistant(ctx)

    monkeypatch.setattr(setup_screen, "setup_assistant", fake_assistant)
    monkeypatch.setattr(
        HealthMonitor, "start_background", lambda self, *a, **k: seen.update(monitor=seen["monitor"] + 1)
    )
    if demo:
        monkeypatch.setattr("src.ui.cli.load_config", lambda: load_config({"demo": True}))
    assert cli._run_tui(argparse.Namespace(plain=plain, global_model=None)) == 0
    return seen


def test_the_assistant_and_the_check_start_only_in_an_interactive_real_session(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _start(monkeypatch, tty=True, plain=False)
    assert seen["assistant"] == 1 and seen["monitor"] == 1 and seen["ctx"].health is not None
    for kwargs in ({"tty": False, "plain": False}, {"tty": True, "plain": True}, {"tty": True, "plain": False, "demo": True}):
        seen = _start(monkeypatch, **kwargs)
        assert seen["assistant"] == 0 and seen["monitor"] == 0 and seen["ctx"].health is None


def test_the_assistant_does_not_reopen_after_it_is_done_or_skipped_and_start_check_can_be_off(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_settings(data_root, UserSettings(setup_skipped_at="x", start_check=False))
    seen = _start(monkeypatch, tty=True, plain=False)
    assert seen["assistant"] == 0 and seen["monitor"] == 0
    save_settings(data_root, UserSettings(setup_done_at="x"))
    seen = _start(monkeypatch, tty=True, plain=False)
    assert seen["assistant"] == 0 and seen["monitor"] == 1


# ------------------------------------------------------------------ CLI


def test_setup_check_exit_codes_and_help(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("src.services.model_check.shutil.which", HAS_PROGRAM)
    monkeypatch.setattr("src.ui.cli._open_runtime", lambda model=None: FakeRuntime({"one_shot": ["ok"]}))
    assert main(["setup", "--check"]) == 0
    monkeypatch.setattr("src.ui.cli._open_runtime", lambda model=None: failing("llm_start_failed", "boom raw"))
    assert main(["setup", "--check"]) == 1
    assert "boom raw" in capsys.readouterr().out
    monkeypatch.setattr("src.services.model_check.shutil.which", NO_PROGRAM)
    assert main(["setup", "--check"]) == 1
    with pytest.raises(SystemExit) as stop:
        main(["setup", "--help"])
    assert stop.value.code == 0


def test_cli_errors_keep_their_exact_message(
    data_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = failing("llm_call_failed")
    runtime.script = {"one_shot": [OpencodeError("mensaje exacto", code="llm_call_failed", details="d")]}
    monkeypatch.setattr("src.ui.cli._open_runtime", lambda model=None: runtime)
    assert main(["cast", "generate", "--count", "2"]) == 1
    out = capsys.readouterr().out
    assert "mensaje exacto" in out and "Pide ayuda" not in out


# ------------------------------------------------------------------ friendly errors


@pytest.mark.parametrize("code", ["llm_sdk_missing", "llm_start_failed", "llm_call_failed", "llm_empty_reply"])
def test_friendly_text_has_no_technical_words_and_keeps_the_details(code: str) -> None:
    exc = OpencodeError("Texto con opencode, PATH, SDK, JSON, credenciales y --model", code=code, details="RAW")
    message = friendly(exc)
    for word in ("opencode", "PATH", "SDK", "JSON", "credenciales", "--model"):
        assert word not in message.text and word not in message.next_step
    assert message.next_step == "Pide ayuda a quien te lo instaló." and message.details == "RAW"


def test_an_error_without_a_code_and_without_plain_text_gets_the_generic_sentence() -> None:
    message = friendly(AppError("Algo pasó."))
    assert message.text == "Algo salió mal. Lo que ya estaba guardado se conserva."
    assert message.next_step == "Pulsa Enter para seguir. Si se repite, pide ayuda a quien te lo instaló."
    assert message.details == "Algo pasó."


def test_the_screen_shows_the_friendly_text_and_d_the_technical_one(data_root: Path) -> None:
    exc = OpencodeError("Texto técnico original", code="llm_call_failed", details="RAW DETAILS")
    ctx, reader = make_ctx(["d"], plain=False)
    ctx.error(exc)
    text = screen_text(ctx)
    assert "La inteligencia artificial no respondió" in text and "Pide ayuda a quien te lo instaló." in text
    assert "RAW DETAILS" in text and "Texto técnico original" in text and "argsim.log" in text
    assert "Detalles técnicos" in reader.prompts[0]
    ctx, _ = make_ctx([""], plain=False)
    ctx.error(exc)
    assert "RAW DETAILS" not in screen_text(ctx)


def test_plain_mode_prints_the_exact_message(data_root: Path) -> None:
    ctx, reader = make_ctx([])
    ctx.error(OpencodeError("Texto técnico original", code="llm_call_failed", details="RAW"))
    assert "Texto técnico original" in screen_text(ctx) and reader.prompts == []


# ------------------------------------------------------------------ briefing failures


def test_a_second_failure_of_the_same_character_gets_the_second_text(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    from src.ui.tui.briefing_review import build_flow

    make_v2("s")
    runtime = FakeRuntime({"one_shot": ["basura", "basura", "basura", "basura"]})
    ctx, _ = make_ctx(runtime=runtime)
    build_flow(ctx, "s")
    first = screen_text(ctx)
    assert first.count("No pude hacer pensar a") == 2 and "Sigue sin funcionar" not in first
    assert "Ningún personaje pudo pensar su punto de partida" in first or "no pudieron pensar" in first
    build_flow(ctx, "s")
    assert screen_text(ctx).count("Sigue sin funcionar. Pide ayuda a quien te lo instaló.") == 2


# ------------------------------------------------------------------ demo and settings screen


def test_hub_key_p_switches_to_the_demo_with_one_banner_line_per_screen(data_root: Path) -> None:
    ctx, _ = make_ctx(["p", "q"], runtime=FakeRuntime({}))
    ctx.health = HealthMonitor()
    assert run_tui(ctx) == 0
    assert ctx.demo and load_config().demo and load_config().model == "demo"
    assert ctx.health.state().state == "demo"
    with ctx.runtime() as runtime:
        assert runtime.one_shot(prompts.HEALTH_CHECK_PROMPT) == "ok"
    ctx, _ = make_ctx(demo=True)
    show_start(ctx, [])
    assert screen_text(ctx).count("PRUEBA: las respuestas son inventadas") == 1


def test_the_settings_form_changes_the_editor_and_runs_the_assistant(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.ui.tui import tools

    ctx, _ = make_ctx(["2", "2", "b", "b"])  # Programa para escribir textos > escribir aquí
    tools.show_settings(ctx)
    assert load_settings(data_root).editor == "none"
    ctx, _ = make_ctx(["2", "3", "mi-editor --wait", "b"])
    tools.show_settings(ctx)
    assert load_settings(data_root).editor == "mi-editor --wait"
    ctx, _ = make_ctx(["2", "1", "b"])
    tools.show_settings(ctx)
    assert load_settings(data_root).editor is None
    ran: list[bool] = []
    monkeypatch.setattr(tools, "setup_assistant", lambda *a, **k: ran.append(True))
    ctx, _ = make_ctx(["5", "b"])
    tools.show_settings(ctx)
    assert ran == [True]


def test_the_settings_form_opens_the_folder_with_the_system_command(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.ui.tui import files, tools

    calls: list[list[str]] = []
    monkeypatch.setattr(files.subprocess, "run", lambda cmd, **kw: calls.append(list(cmd)))
    monkeypatch.setattr(files.shutil, "which", lambda name: "/x/" + name)
    ctx, _ = make_ctx(["3", "b"])
    tools.show_settings(ctx)
    assert len(calls) == 1 and str(data_root) in calls[0][-1]


# ------------------------------------------------------------------ review fixes


def test_a_successful_assistant_test_skips_the_background_check(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _start(monkeypatch, tty=True, plain=False, assistant=lambda ctx: ctx.health.record_success())
    assert seen["assistant"] == 1 and seen["monitor"] == 0


def test_save_without_testing_resets_the_health_to_unknown(tmp_path: Path) -> None:
    ctx, _ = make_ctx(runtime=FakeRuntime({}))
    ctx.health = HealthMonitor(ModelHealth("failed", "call_failed"))
    ctx.prompter._read = _typed(["1", "1", "2", "2"])
    assert setup_assistant(ctx, SettingsStore(DataLayout(tmp_path)), HAS_PROGRAM) is True
    assert ctx.health.state().state == "unknown"


def test_the_test_uses_the_chosen_model_even_with_a_model_flag(tmp_path: Path) -> None:
    from src.config import set_cli_overrides

    set_cli_overrides({"model": "flag/model"})
    tried: list[str] = []

    def trial(model: str) -> FakeRuntime:
        tried.append(model)
        return FakeRuntime({"one_shot": ["ok"]})

    ctx, _ = make_ctx(runtime=FakeRuntime({}))
    ctx.trial_runtime_factory = trial
    ctx.prompter._read = _typed(["1", "2", "prov/chosen", "2", "1"])
    assert setup_assistant(ctx, SettingsStore(DataLayout(tmp_path)), HAS_PROGRAM) is True
    assert tried == ["prov/chosen"]


def test_stop_closes_the_runtime_of_the_background_check_without_hanging() -> None:
    release = threading.Event()
    runtime = FakeRuntime({"one_shot": ["ok"]}, latency=release)
    monitor = HealthMonitor()
    monitor.start_background(lambda: runtime, HAS_PROGRAM)
    assert runtime.call_started.wait(5)
    monitor.stop(wait_s=0.05)  # the call is still blocked: stop must return anyway
    assert runtime.closed
    release.set()


def test_user_aborts_and_cancellations_are_not_model_failures() -> None:
    monitor = HealthMonitor()
    runtime = TrackedRuntime(FakeRuntime({"one_shot": [KeyboardInterrupt()], "s": [LLMError("x")]}), monitor)
    with pytest.raises(KeyboardInterrupt):
        runtime.one_shot("p")
    assert monitor.state().state == "unknown"
    session = runtime.open_session("s")
    session.abort()
    with pytest.raises(LLMError):
        session.send("p")
    assert monitor.state().state == "unknown"
