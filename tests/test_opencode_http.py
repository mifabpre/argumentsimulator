"""The opencode 2.x HTTP layer, tested against a fake local server (no real opencode, no LLM)."""

from __future__ import annotations

import base64
import json
import sys
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from src.config import AppConfig
from src.llm import opencode_adapter as adapter
from src.llm.opencode_adapter import (
    OpencodeError,
    OpencodeRuntime,
    ServerHandle,
    _Http,
    _HttpError,
    _turn_result,
    wait_until_ready,
)

PASSWORD = "s3cret-test-password"
AUTH = "Basic " + base64.b64encode(f"opencode:{PASSWORD}".encode()).decode()


class FakeOpencode:
    """Implements the routes of opencode 2.x that the adapter uses."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.reply = "hola desde el modelo"
        self.outcome = "succeeded"
        self.error: dict[str, Any] | None = None
        self.idle_after_waits = 1  # the idle item shows up after this many /wait calls
        self.wait_delay_s = 0.0
        self.force_status: dict[str, int] = {}  # "METHOD path-prefix" -> status
        self.waits = 0
        self.sessions: set[str] = set()
        self._counter = 0
        self.messages: list[dict[str, Any]] = []  # newest first
        self.page_size: int | None = None  # None: one page with everything
        self.info: Any = {"version": "2.5.1", "pid": 1, "urls": [], "paths": {"tmp": "."}}

    def next_id(self, prefix: str) -> str:
        self._counter += 1
        return f"{prefix}{self._counter:04d}"


def _make_handler(state: FakeOpencode) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:  # keep the test output quiet
            pass

        def _send(self, status: int, payload: Any = None) -> None:
            data = b"" if payload is None else json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self) -> Any:
            length = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(length)) if length else None

        def _route(self, method: str) -> None:
            full_path = self.path
            path, _, query = full_path.partition("?")
            params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
            body = self._body()
            state.calls.append((method, full_path, body))
            if self.headers.get("Authorization") != AUTH:
                return self._send(401, {"_tag": "UnauthorizedError", "message": "bad credentials"})
            for key, status in state.force_status.items():
                forced_method, prefix = key.split(" ", 1)
                if forced_method == method and path.startswith(prefix):
                    return self._send(status, {"_tag": "Forced", "message": f"forced {status}"})
            if method == "GET" and path == "/api/info":
                return self._send(200, state.info)
            if method == "POST" and path == "/api/session":
                sid = state.next_id("ses_")
                state.sessions.add(sid)
                return self._send(200, {"data": {"id": sid, "agent": body.get("agent")}})
            parts = path.split("/")
            if len(parts) >= 4 and parts[1] == "api" and parts[2] == "session" and parts[3] in state.sessions:
                sid = parts[3]
                tail = "/".join(parts[4:])
                if method == "DELETE" and not tail:
                    state.sessions.discard(sid)
                    return self._send(204)
                if method == "POST" and tail == "prompt":
                    mid = state.next_id("msg_")
                    state.messages.insert(0, {"id": mid, "type": "user", "text": body["text"]})
                    return self._send(200, {"data": {"id": mid, "sessionID": sid, "type": "user"}})
                if method == "POST" and tail == "interrupt":
                    return self._send(200, {"interrupted": True})
                if method == "GET" and tail == "message":
                    offset = int(params["cursor"][3:]) if params.get("cursor", "").startswith("off") else 0
                    size = state.page_size or len(state.messages) or 1
                    page = state.messages[offset : offset + size]
                    payload: dict[str, Any] = {"data": page}
                    if offset + size < len(state.messages):
                        payload["cursor"] = {"next": f"off{offset + size}"}
                    return self._send(200, payload)
            if method == "POST" and path.startswith("/api/experimental/session/") and path.endswith("/wait"):
                time.sleep(state.wait_delay_s)
                state.waits += 1
                if state.waits >= state.idle_after_waits and state.messages and state.messages[0]["type"] == "user":
                    if state.outcome == "succeeded":
                        text = state.reply
                        if text:
                            state.messages.insert(
                                0,
                                {
                                    "id": state.next_id("msg_"),
                                    "type": "assistant",
                                    "content": [{"type": "text", "text": text}],
                                },
                            )
                    idle: dict[str, Any] = {"id": state.next_id("msg_"), "type": "idle", "outcome": state.outcome}
                    if state.error:
                        idle["error"] = state.error
                    state.messages.insert(0, idle)
                return self._send(204)
            self._send(404, {"_tag": "NotFound", "message": "no such route"})

        def do_GET(self) -> None:
            self._route("GET")

        def do_POST(self) -> None:
            self._route("POST")

        def do_DELETE(self) -> None:
            self._route("DELETE")

    return Handler


@pytest.fixture
def fake() -> Iterator[tuple[FakeOpencode, str]]:
    state = FakeOpencode()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def _runtime(
    monkeypatch: pytest.MonkeyPatch,
    url: str,
    *,
    password: str | None = PASSWORD,
    timeout_s: float = 5.0,
    launcher: Callable[..., ServerHandle] | None = None,
) -> OpencodeRuntime:
    monkeypatch.setattr(adapter, "find_opencode", lambda *a, **k: "opencode")
    monkeypatch.setattr(adapter, "launch_server", launcher or (lambda *a, **k: ServerHandle(url, password)))
    return OpencodeRuntime("opencode-go/deepseek-v4.1-flash", AppConfig(llm_timeout_s=timeout_s, server_timeout_s=2.0))


# --- happy paths ------------------------------------------------------------------------


def test_one_shot_creates_a_session_with_the_model_and_agent_then_deletes_it(
    fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    state, url = fake
    with _runtime(monkeypatch, url) as runtime:
        assert runtime.one_shot("di hola") == "hola desde el modelo"
    create = next(body for method, path, body in state.calls if (method, path) == ("POST", "/api/session"))
    assert create["agent"] == adapter.AGENT_NAME
    assert create["model"] == {"providerID": "opencode-go", "id": "deepseek-v4.1-flash"}
    assert create["permissions"] == [{"action": "*", "resource": "*", "effect": "deny"}]
    prompts = [body for method, path, body in state.calls if path.endswith("/prompt")]
    assert prompts == [{"text": "di hola"}]
    assert state.sessions == set()  # the throwaway session was deleted


def test_a_session_keeps_its_conversation_and_returns_only_the_new_reply(
    fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    state, url = fake
    with _runtime(monkeypatch, url) as runtime:
        session = runtime.open_session("alvaro")
        state.reply = "primera"
        assert session.send("uno") == "primera"
        state.waits, state.reply = 0, "segunda"
        assert session.send("dos") == "segunda"
    assert state.sessions != set()  # open sessions live as long as the server


def test_the_reply_is_found_even_if_wait_returns_before_the_turn_started(
    fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    state, url = fake
    state.idle_after_waits = 3
    with _runtime(monkeypatch, url) as runtime:
        assert runtime.one_shot("x") == "hola desde el modelo"
    assert state.waits == 3


def test_abort_posts_an_interrupt(fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch) -> None:
    state, url = fake
    with _runtime(monkeypatch, url) as runtime:
        session = runtime.open_session("ines")
        session.abort()
    assert any(method == "POST" and path.endswith("/interrupt") for method, path, _ in state.calls)


def test_abort_never_raises(fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch) -> None:
    state, url = fake
    state.force_status["POST /api/session/"] = 500
    runtime = _runtime(monkeypatch, url)
    runtime.start()
    session = adapter.OpencodeSession(runtime, "ses_missing", "x")
    session.abort()  # a failing interrupt is only logged


def test_close_stops_the_server_and_is_idempotent(
    fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    stopped: list[int] = []

    class Handle(ServerHandle):
        def stop(self) -> None:
            stopped.append(1)

    _, url = fake
    runtime = _runtime(monkeypatch, url, launcher=lambda *a, **k: Handle(url, PASSWORD))
    runtime.start()
    runtime.start()  # already started: no second server
    runtime.close()
    runtime.close()
    assert stopped == [1]


# --- error paths ------------------------------------------------------------------------


def test_a_wrong_password_maps_to_a_start_error(
    fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, url = fake
    runtime = _runtime(monkeypatch, url, password="wrong")
    with pytest.raises(OpencodeError) as caught:
        runtime.open_session("x")
    assert caught.value.code == "llm_start_failed" and "401" in caught.value.details
    assert "wrong" not in caught.value.details and PASSWORD not in str(caught.value)


def test_a_405_on_session_create_maps_to_a_start_error(
    fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    state, url = fake
    state.force_status["POST /api/session"] = 405
    with pytest.raises(OpencodeError) as caught:
        _runtime(monkeypatch, url).open_session("x")
    assert caught.value.code == "llm_start_failed" and "405" in caught.value.details


def test_a_failed_turn_surfaces_the_upstream_message(
    fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    state, url = fake
    state.outcome = "failed"
    state.error = {"type": "provider.no-route", "message": "Model unavailable: opencode-go/x"}
    with pytest.raises(OpencodeError) as caught:
        _runtime(monkeypatch, url).one_shot("hola")
    assert caught.value.code == "llm_call_failed"
    assert "Model unavailable" in caught.value.details


def test_an_interrupted_turn_is_a_call_error(
    fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    state, url = fake
    state.outcome = "interrupted"
    with pytest.raises(OpencodeError) as caught:
        _runtime(monkeypatch, url).one_shot("hola")
    assert caught.value.code == "llm_call_failed"


def test_a_turn_without_text_is_an_empty_reply_error(
    fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    state, url = fake
    state.reply = ""
    with pytest.raises(OpencodeError) as caught:
        _runtime(monkeypatch, url).one_shot("hola")
    assert caught.value.code == "llm_empty_reply"


def test_a_prompt_rejected_with_an_http_error_is_a_call_error(
    fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    state, url = fake
    state.force_status["POST /api/session/ses_0001/prompt"] = 409
    with pytest.raises(OpencodeError) as caught:
        _runtime(monkeypatch, url).one_shot("hola")
    assert caught.value.code == "llm_call_failed" and "409" in caught.value.details


def test_a_timeout_aborts_the_turn_and_maps_to_a_call_error(
    fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    state, url = fake
    state.wait_delay_s = 1.5
    started = time.monotonic()
    with pytest.raises(OpencodeError) as caught:
        _runtime(monkeypatch, url, timeout_s=0.4).one_shot("hola")
    assert time.monotonic() - started < 5
    assert caught.value.code == "llm_call_failed" and "timed out" in caught.value.details
    assert any(path.endswith("/interrupt") for _, path, _ in state.calls)


def test_a_server_that_cannot_launch_maps_to_a_start_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def failing(*args: Any, **kwargs: Any) -> ServerHandle:
        raise _HttpError("the server was not ready after 2s")

    runtime = _runtime(monkeypatch, "http://127.0.0.1:1", launcher=failing)
    with pytest.raises(OpencodeError) as caught:
        runtime.start()
    assert caught.value.code == "llm_start_failed" and "not ready" in caught.value.details


# --- readiness and transport ------------------------------------------------------------


def test_wait_until_ready_returns_when_the_server_answers(fake: tuple[FakeOpencode, str]) -> None:
    _, url = fake
    wait_until_ready(url, PASSWORD, timeout_s=2.0)


def test_wait_until_ready_gives_up_when_nothing_listens() -> None:
    started = time.monotonic()
    with pytest.raises(_HttpError, match="not ready"):
        wait_until_ready("http://127.0.0.1:1", PASSWORD, timeout_s=0.6)
    assert time.monotonic() - started < 5


def test_wait_until_ready_fails_fast_on_a_rejected_password(fake: tuple[FakeOpencode, str]) -> None:
    _, url = fake
    started = time.monotonic()
    with pytest.raises(_HttpError) as caught:
        wait_until_ready(url, "wrong", timeout_s=30.0)
    assert caught.value.status == 401 and time.monotonic() - started < 5


def test_wait_until_ready_stops_when_the_process_died(fake: tuple[FakeOpencode, str]) -> None:
    class Dead:
        returncode = 3

        def poll(self) -> int:
            return 3

    with pytest.raises(_HttpError, match="exit code 3"):
        wait_until_ready("http://127.0.0.1:1", PASSWORD, timeout_s=30.0, proc=Dead())  # type: ignore[arg-type]


def test_the_http_client_sends_basic_auth_and_parses_json(fake: tuple[FakeOpencode, str]) -> None:
    _, url = fake
    assert _Http(url, PASSWORD).request("GET", "/api/info")["version"] == "2.5.1"
    with pytest.raises(_HttpError) as caught:
        _Http(url, None).request("GET", "/api/info")
    assert caught.value.status == 401 and "bad credentials" in str(caught.value)


def test_a_non_json_success_body_is_an_http_error() -> None:
    class Plain(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            data = b"<html>spa</html>"
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Plain)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(_HttpError, match="not JSON"):
            _Http(f"http://127.0.0.1:{server.server_address[1]}", None).request("GET", "/session")
    finally:
        server.shutdown()
        server.server_close()


# --- pure helpers -----------------------------------------------------------------------


def test_turn_result_ignores_messages_older_than_our_prompt() -> None:
    messages = {
        "data": [
            {"id": "m5", "type": "idle", "outcome": "succeeded"},
            {"id": "m4", "type": "assistant", "content": [{"type": "text", "text": "b"}, {"type": "reasoning", "text": "x"}]},
            {"id": "m3", "type": "user"},
            {"id": "m2", "type": "idle", "outcome": "failed"},
            {"id": "m1", "type": "assistant", "content": [{"type": "text", "text": "old"}]},
        ]
    }
    idle, reply = _turn_result(messages, "m3")
    assert idle is not None and idle["outcome"] == "succeeded" and reply == "b"
    assert _turn_result({"data": [{"id": "m3", "type": "user"}]}, "m3") == (None, "")


def test_find_opencode_resolves_an_npm_cmd_shim_to_the_real_exe(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe_dir = tmp_path / "node_modules" / "@opencode" / "cli" / "bin"
    exe_dir.mkdir(parents=True)
    exe = exe_dir / "opencode.exe"
    exe.write_bytes(b"")
    shim = tmp_path / "opencode.cmd"
    shim.write_text('@ECHO off\n"%dp0%\\node_modules\\@opencode\\cli\\bin\\opencode.exe"   %*\n', encoding="utf-8")
    assert adapter._resolve_wrapper(str(shim)).lower().endswith("opencode.exe") or sys.platform != "win32"
    monkeypatch.setattr(adapter.shutil, "which", lambda name: str(shim) if name == "opencode" else None)
    found = adapter.find_opencode()
    assert found is not None and (found.lower().endswith("opencode.exe") or sys.platform != "win32")


# --- review fixes -----------------------------------------------------------------------


def test_turn_result_without_our_message_means_the_turn_has_not_started() -> None:
    old_turn = {"data": [{"id": "m2", "type": "idle", "outcome": "succeeded"},
                         {"id": "m1", "type": "assistant", "content": [{"type": "text", "text": "old"}]}]}
    assert _turn_result(old_turn, "m9") == (None, "")


def test_the_reply_is_found_across_pages(fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch) -> None:
    state, url = fake
    state.page_size = 1  # idle, assistant, user: three pages
    with _runtime(monkeypatch, url) as runtime:
        session = runtime.open_session("ines")
        assert session.send("uno") == "hola desde el modelo"
    reads = [path for method, path, _ in state.calls if method == "GET" and "/message" in path]
    assert len(reads) >= 3 and "cursor=" in reads[-1]


def test_a_stale_older_reply_is_never_returned(fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch) -> None:
    state, url = fake
    state.idle_after_waits = 10**6  # the new turn never finishes
    state.messages = [
        {"id": "msg_old2", "type": "idle", "outcome": "succeeded"},
        {"id": "msg_old1", "type": "assistant", "content": [{"type": "text", "text": "vieja"}]},
    ]
    with pytest.raises(OpencodeError) as caught:
        _runtime(monkeypatch, url, timeout_s=0.6).one_shot("nueva")
    assert "vieja" not in str(caught.value) and caught.value.code == "llm_call_failed"


def test_a_session_whose_interrupt_failed_refuses_the_next_send(
    fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    state, url = fake
    state.wait_delay_s = 1.0
    state.force_status["POST /api/session/ses_0001/interrupt"] = 500
    with _runtime(monkeypatch, url, timeout_s=0.3) as runtime:
        session = runtime.open_session("pepe")
        with pytest.raises(OpencodeError):
            session.send("uno")
        prompts_before = sum(1 for _, path, _ in state.calls if path.endswith("/prompt"))
        with pytest.raises(OpencodeError, match="could not be interrupted") as caught:
            session.send("dos")
        assert caught.value.code == "llm_call_failed"
        assert sum(1 for _, path, _ in state.calls if path.endswith("/prompt")) == prompts_before


def test_readiness_rejects_an_answer_that_does_not_look_like_opencode(fake: tuple[FakeOpencode, str]) -> None:
    state, url = fake
    state.info = {"hello": "world"}
    with pytest.raises(_HttpError, match="not ready"):
        wait_until_ready(url, PASSWORD, timeout_s=0.5)


def test_the_session_create_error_names_the_persona(fake: tuple[FakeOpencode, str], monkeypatch: pytest.MonkeyPatch) -> None:
    state, url = fake
    state.force_status["POST /api/session"] = 500
    with pytest.raises(OpencodeError) as caught:
        _runtime(monkeypatch, url).open_session("alvaro")
    assert "'alvaro'" in str(caught.value)


def test_server_output_is_logged_not_shown(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    class FakeProc:
        pid = 1
        returncode = 1
        stdout = iter([])

        def poll(self) -> int:
            return 1

        def wait(self, timeout: float | None = None) -> int:
            return 1

    monkeypatch.setattr(adapter, "_spawn", lambda *a, **k: FakeProc())
    monkeypatch.setattr(adapter, "_kill_tree", lambda proc: None)
    monkeypatch.setattr(adapter, "_drain", lambda stream, tail: tail.append("boom: secret detail"))
    with caplog.at_level("WARNING", logger="src.llm.opencode_adapter"):
        with pytest.raises(_HttpError) as caught:
            adapter.launch_server("opencode", "opencode-go/x", 1.0)
    assert "secret detail" not in str(caught.value)
    assert "secret detail" in caplog.text


@pytest.mark.skipif(sys.platform != "win32", reason="taskkill is Windows only")
def test_windows_kills_the_tree_even_if_the_parent_already_exited(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[list[str]] = []

    class Dead:
        pid = 4321

        def poll(self) -> int:
            return 0

        def wait(self, timeout: float | None = None) -> int:
            return 0

    def fake_run(cmd: list[str], **kwargs: Any) -> None:
        ran.append(cmd)
        raise OSError("taskkill missing")  # failures are ignored

    monkeypatch.setattr(adapter.subprocess, "run", fake_run)
    adapter._kill_tree(Dead())  # type: ignore[arg-type]
    assert ran == [["taskkill", "/PID", "4321", "/T", "/F"]]
