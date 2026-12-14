"""The only module that talks to opencode: the real ``LLMRuntime``.

The module starts ``opencode serve`` itself and speaks the opencode 2.x HTTP API with
the standard library. Facts that shape it (verified against opencode 2.5.1):

1. The server is protected with HTTP Basic auth (user ``opencode``). We choose the
   password through ``OPENCODE_SERVER_PASSWORD`` and keep it in memory only.
2. ``OPENCODE_CONFIG_CONTENT`` injects a dedicated agent, which we pick when we create
   each session. Without it the host's default agent would answer.
3. ``POST /api/session/{id}/prompt`` only queues the user message. The answer is read
   after ``POST /api/experimental/session/{id}/wait`` returns, from
   ``GET /api/session/{id}/message`` (newest first). A final ``idle`` item says how the
   turn ended (``succeeded``, ``failed`` with an error, or ``interrupted``).
4. A failed upstream call does not raise: it ends the turn with outcome ``failed`` or
   with no text. Every call validates that text came back and raises a readable error.
"""

from __future__ import annotations

import atexit
import base64
import http.client
import json
import logging
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, NoReturn
from urllib.parse import quote, urlsplit

from ..config import DEFAULT_MODEL, AppConfig, load_config
from ..errors import LLMError

logger = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_MODEL",
    "OpencodeError",
    "OpencodeRuntime",
    "OpencodeSession",
    "ServerHandle",
    "find_opencode",
    "launch_server",
]

AGENT_NAME = "debate-agent"
SERVER_USER = "opencode"
_LOOPBACK = "127.0.0.1"
_READY_POLL_S = 0.25
_WAIT_RETRY_S = 0.2


class OpencodeError(LLMError, RuntimeError):
    """Raised when a model call cannot produce usable text."""


class _HttpError(Exception):
    """A non-2xx answer, an unreadable answer or a transport failure."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def resolve_model(explicit: str | None = None) -> str:
    """Resolve the model as: explicit flag > OPENCODE_MODEL env var > default."""
    return explicit or load_config().model


def _split_model(model: str) -> dict[str, str]:
    if "/" in model:
        provider, model_id = model.split("/", 1)
        return {"providerID": provider, "modelID": model_id}
    return {"providerID": "opencode", "modelID": model}


def build_config(model: str) -> dict[str, Any]:
    """Config injected into the spawned opencode server."""
    return {
        "default_agent": AGENT_NAME,
        "agent": {
            AGENT_NAME: {
                "description": "Participante del simulador de debate",
                "mode": "primary",
                "model": model,
                "prompt": (
                    "Eres un participante en un debate estructurado multiagente. "
                    "Mantente en el personaje en todo momento y sigue exactamente el "
                    "protocolo de turno indicado en la conversación."
                ),
                "tools": {"bash": False, "edit": False, "read": False, "write": False},
            }
        },
    }


# --- finding the program ----------------------------------------------------------------


def _resolve_wrapper(path: str) -> str:
    """If ``path`` is an npm ``.cmd``/``.bat`` shim, return the real ``.exe`` it launches."""
    if not path.lower().endswith((".cmd", ".bat")):
        return path
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            match = re.search(r'"([^"]+\.exe)"', line)
            if match:
                full = match.group(1).replace("%dp0%", os.path.dirname(path)).replace("/", "\\")
                full = os.path.normpath(full)
                if os.path.isfile(full):
                    return os.path.realpath(full)
    except OSError:
        pass
    return path


def find_opencode(name: str = "opencode") -> str | None:
    """Path of the opencode program, or None. A Windows npm shim resolves to the real exe."""
    candidates = [name] + ([f"{name}.exe", f"{name}.cmd"] if sys.platform == "win32" else [])
    for candidate in candidates:
        found = shutil.which(candidate)
        if found:
            return _resolve_wrapper(found)
    local = Path.home() / ".opencode" / "bin" / (f"{name}.exe" if sys.platform == "win32" else name)
    return str(local) if local.is_file() else None


# --- the server process -----------------------------------------------------------------


def _basic_auth(password: str | None) -> str | None:
    if not password:
        return None
    return "Basic " + base64.b64encode(f"{SERVER_USER}:{password}".encode()).decode()


def _kill_tree(proc: subprocess.Popen[Any]) -> None:
    """Stop the process and everything it started (Windows too). Never raises."""
    try:
        if sys.platform == "win32":
            # Always run it: children can outlive a parent that already exited.
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    capture_output=True,
                    timeout=15,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            except Exception as exc:  # taskkill failing must not stop the cleanup
                logger.debug("taskkill failed: %s", exc)
        else:
            import signal

            def signal_group(sig: int) -> None:
                try:
                    os.killpg(proc.pid, sig)
                except (ProcessLookupError, PermissionError):
                    pass

            signal_group(signal.SIGTERM)
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
            signal_group(signal.SIGKILL)  # the group may outlive its leader
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=10)
    except Exception as exc:  # pragma: no cover - depends on the OS state
        logger.warning("could not stop the opencode server cleanly: %s", exc)


class ServerHandle:
    """A running opencode server: its URL, its password and the process to stop."""

    def __init__(
        self,
        url: str,
        password: str | None,
        proc: subprocess.Popen[Any] | None = None,
        workdir: str | None = None,
    ):
        self.url = url.rstrip("/")
        self.password = password
        self.proc = proc
        self.workdir = workdir
        self._stopped = False

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        _LIVE.discard(self)
        if self.proc is not None:
            _kill_tree(self.proc)
        if self.workdir:
            shutil.rmtree(self.workdir, ignore_errors=True)


_LIVE: set[ServerHandle] = set()


@atexit.register
def _stop_live_servers() -> None:  # pragma: no cover - runs at interpreter exit
    for handle in list(_LIVE):
        handle.stop()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((_LOOPBACK, 0))
        return int(sock.getsockname()[1])


def _drain(stream: Any, tail: list[str]) -> None:
    """Read server output so the pipe never fills; keep the last lines for diagnostics."""
    try:
        for line in iter(stream.readline, ""):
            tail.append(line.rstrip())
            del tail[:-20]
    except (OSError, ValueError):  # pragma: no cover - the pipe closed
        pass


def wait_until_ready(
    url: str, password: str | None, timeout_s: float, proc: subprocess.Popen[Any] | None = None
) -> None:
    """Poll ``GET /api/info`` until opencode answers (it must report a version), or raise."""
    client = _Http(url, password)
    deadline = time.monotonic() + timeout_s
    last = "no answer"
    while True:
        if proc is not None and proc.poll() is not None:
            raise _HttpError(f"the server stopped with exit code {proc.returncode}")
        try:
            info = client.request("GET", "/api/info", timeout=min(5.0, max(0.5, timeout_s)))
            if not (isinstance(info, dict) and info.get("version")):  # ServerInfo: top-level version
                raise _HttpError("the answer of /api/info does not look like opencode", 200)
            return
        except _HttpError as exc:
            if exc.status in (401, 403):  # it is up but refuses us: waiting will not help
                raise
            last = str(exc)
        if time.monotonic() >= deadline:
            raise _HttpError(f"the server was not ready after {timeout_s:.0f}s ({last})")
        time.sleep(_READY_POLL_S)


def _spawn(cmd: list[str], **kwargs: Any) -> subprocess.Popen[Any]:
    """The only place that starts the server process (tests replace it)."""
    return subprocess.Popen(cmd, **kwargs)


def launch_server(binary: str, model: str, ready_timeout_s: float) -> ServerHandle:
    """Start ``opencode serve`` on a free local port and wait until it answers."""
    password = secrets.token_urlsafe(24)
    port = _free_port()
    workdir = tempfile.mkdtemp(prefix="argsim-opencode-")  # keeps the project folder out of reach
    env = dict(os.environ)
    env["OPENCODE_CONFIG_CONTENT"] = json.dumps(build_config(model))
    env["OPENCODE_SERVER_PASSWORD"] = password
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    proc = _spawn(
        [binary, "serve", "--hostname", _LOOPBACK, "--port", str(port)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
        cwd=workdir,
        text=True,
        encoding="utf-8",
        errors="replace",
        **kwargs,
    )
    handle = ServerHandle(f"http://{_LOOPBACK}:{port}", password, proc, workdir)
    _LIVE.add(handle)
    tail: list[str] = []
    threading.Thread(target=_drain, args=(proc.stdout, tail), daemon=True).start()
    try:
        wait_until_ready(handle.url, password, ready_timeout_s, proc)
    except Exception as exc:
        handle.stop()
        output = " | ".join(line for line in tail if line and password not in line)
        if output:
            logger.warning("opencode server output before it failed: %s", output)
        raise _HttpError(str(exc)) from exc
    return handle


# --- the HTTP layer ---------------------------------------------------------------------


class _Http:
    """Minimal JSON client. One connection per request, so abort() can run in parallel."""

    def __init__(self, url: str, password: str | None):
        parts = urlsplit(url)
        self._host = parts.hostname or _LOOPBACK
        self._port = parts.port or 80
        self._auth = _basic_auth(password)

    def request(
        self, method: str, path: str, body: Any = None, timeout: float = 30.0
    ) -> Any:
        headers = {"Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if self._auth:
            headers["Authorization"] = self._auth
        conn = http.client.HTTPConnection(self._host, self._port, timeout=timeout)
        try:
            conn.request(method, path, body=data, headers=headers)
            response = conn.getresponse()
            raw = response.read()
        except TimeoutError as exc:
            raise _HttpError(f"{method} {path} timed out after {timeout:.0f}s") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise _HttpError(f"{method} {path} failed: {exc}") from exc
        finally:
            conn.close()
        text = raw.decode("utf-8", errors="replace")
        if not 200 <= response.status < 300:
            raise _HttpError(f"HTTP {response.status}: {_error_message(text)}", response.status)
        if not text.strip():
            return None
        try:
            return json.loads(text)
        except ValueError as exc:
            raise _HttpError(f"{method} {path} returned something that is not JSON", response.status) from exc


def _error_message(text: str) -> str:
    try:
        data = json.loads(text)
    except ValueError:
        return text.strip()[:200] or "no details"
    if isinstance(data, dict):
        return str(data.get("message") or data.get("_tag") or "no details")[:200]
    return "no details"


# --- reading an answer ------------------------------------------------------------------


def _assistant_text(item: dict[str, Any]) -> str:
    chunks = [
        str(part["text"])
        for part in item.get("content") or []
        if isinstance(part, dict) and part.get("type") == "text" and part.get("text")
    ]
    return "\n".join(chunks).strip()


def _turn_result(messages: Any, user_id: str) -> tuple[dict[str, Any] | None, str]:
    """From a newest-first message list: (the ``idle`` item closing our turn, the reply text).

    Only items newer than our user message count. If our message is not in the list the
    turn has not started (or the page is too short): ``(None, "")``, never an older reply.
    """
    items = messages.get("data") if isinstance(messages, dict) else messages
    idle: dict[str, Any] | None = None
    texts: list[str] = []
    found = False
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if item.get("id") == user_id:
            found = True
            break
        kind = item.get("type")
        if kind == "idle" and idle is None:
            idle = item
        elif kind == "assistant":
            text = _assistant_text(item)
            if text:
                texts.append(text)
    if not found:
        return None, ""
    texts.reverse()
    return idle, "\n".join(texts).strip()


_PAGE_SIZE = 100
_MAX_PAGES = 50


def _fetch_messages(client: _Http, session_id: str, user_id: str, timeout: float) -> list[Any]:
    """Newest-first messages, paging back until our user message shows up (or no more pages)."""
    base = f"/api/session/{session_id}/message"
    path = f"{base}?order=desc&limit={_PAGE_SIZE}"
    collected: list[Any] = []
    for _ in range(_MAX_PAGES):
        page = client.request("GET", path, timeout=timeout)
        items = page.get("data") if isinstance(page, dict) else page
        items = items if isinstance(items, list) else []
        collected.extend(items)
        if any(isinstance(i, dict) and i.get("id") == user_id for i in items) or not items:
            break
        cursor = page.get("cursor") if isinstance(page, dict) else None
        token = cursor.get("next") if isinstance(cursor, dict) else None
        if not token:
            break
        path = f"{base}?cursor={quote(str(token), safe='')}&limit={_PAGE_SIZE}"
    return collected


class OpencodeSession:
    """One persistent opencode conversation; implements ``llm.port.LLMSession``."""

    def __init__(self, runtime: OpencodeRuntime, raw_session: Any, label: str = ""):
        self._runtime = runtime
        self._raw = raw_session
        self.label = label

    def send(self, text: str) -> str:
        return self._runtime.send(self._raw, text, label=self.label)

    def abort(self) -> None:
        """Best-effort cancel of the in-flight prompt."""
        try:
            self._runtime.abort(self._raw)
        except Exception as exc:  # pragma: no cover - depends on the server state
            logger.warning("abort failed for session %r: %s", self.label, exc)


class OpencodeRuntime:
    """Owns one opencode server; implements ``llm.port.LLMRuntime``."""

    def __init__(self, model: str | None = None, config: AppConfig | None = None):
        self.config = config or load_config()
        self.model = resolve_model(model)
        self._resolved_model = _split_model(self.model)
        self._server: ServerHandle | None = None
        self._http: _Http | None = None
        self._stuck: set[str] = set()  # sessions whose timed-out turn could not be interrupted

    def __enter__(self) -> OpencodeRuntime:
        self.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def start(self) -> None:
        if self._server is not None:
            return
        binary = find_opencode()
        if binary is None:
            raise OpencodeError(
                "Falta un componente del programa (opencode). Vuelve a hacer la instalación "
                "(mira LEEME.txt) o pide ayuda a quien te lo instaló.",
                code="llm_sdk_missing",
                details="The 'opencode' program was not found.",
            )
        try:
            server = launch_server(binary, self.model, self.config.server_timeout_s)
        except Exception as exc:
            logger.warning("could not start the opencode server: %s", exc)
            raise OpencodeError(
                f"No se pudo iniciar el servidor de opencode: {exc}. "
                "Comprueba que el programa 'opencode' funciona y reintenta.",
                code="llm_start_failed",
                details=str(exc),
            ) from exc
        self._server = server
        self._http = _Http(server.url, server.password)

    def close(self) -> None:
        server, self._server, self._http = self._server, None, None
        if server is not None:
            server.stop()

    # -- sessions and prompts --

    def _client(self) -> _Http:
        if self._server is None or self._http is None:
            self.start()
        assert self._http is not None
        return self._http

    def _create_raw_session(self, label: str) -> str:
        client = self._client()
        body = {
            "agent": AGENT_NAME,
            "model": {
                "providerID": self._resolved_model["providerID"],
                "id": self._resolved_model["modelID"],
            },
            "title": f"debate {label}".strip(),
            # Debaters only talk: deny every tool (the 2.x replacement of the agent "tools" map).
            "permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
        }
        try:
            answer = client.request("POST", "/api/session", body, timeout=self.config.server_timeout_s)
            return str(answer["data"]["id"])
        except (_HttpError, KeyError, TypeError) as exc:
            logger.warning("could not create a session label=%r: %s", label, exc)
            raise OpencodeError(
                f"No se pudo crear una sesión para '{label}': {exc}. Reintenta.",
                code="llm_start_failed",
                details=str(exc),
            ) from exc

    def abort(self, session_id: str) -> None:
        """Ask the server to interrupt the running turn of a session."""
        if self._http is not None:
            self._http.request("POST", f"/api/session/{session_id}/interrupt", timeout=10.0)

    def _run_turn(self, session_id: str, text: str) -> tuple[dict[str, Any] | None, str]:
        client = self._client()
        timeout = self.config.llm_timeout_s
        deadline = time.monotonic() + timeout
        queued = client.request(
            "POST", f"/api/session/{session_id}/prompt", {"text": text}, timeout=self.config.server_timeout_s
        )
        user_id = str(queued["data"]["id"])
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _HttpError(f"the model did not answer within {timeout:.0f}s")
            client.request("POST", f"/api/experimental/session/{session_id}/wait", timeout=remaining)
            messages = _fetch_messages(client, session_id, user_id, min(30.0, remaining))
            idle, reply = _turn_result(messages, user_id)
            if idle is not None:
                return idle, reply
            time.sleep(_WAIT_RETRY_S)  # the turn had not started yet when wait returned

    def send(self, session: Any, text: str, label: str = "") -> str:
        """Send one prompt and return its text, or raise OpencodeError."""
        started = time.monotonic()
        if str(session) in self._stuck:
            self._raise_call_failed(
                label, started, "the previous turn of this session could not be interrupted"
            )
        try:
            idle, reply = self._run_turn(str(session), text)
        except (_HttpError, KeyError, TypeError) as exc:
            try:
                self.abort(str(session))
            except Exception as abort_exc:  # the turn may still be running: do not queue behind it
                logger.warning("interrupt failed label=%r: %s", label, abort_exc)
                self._stuck.add(str(session))
            self._raise_call_failed(label, started, str(exc))
        outcome = (idle or {}).get("outcome")
        if outcome == "failed":
            error = (idle or {}).get("error")
            detail = (error.get("message") if isinstance(error, dict) else None) or "the model call failed"
            self._raise_call_failed(label, started, str(detail))
        if outcome == "interrupted":
            self._raise_call_failed(label, started, "the call was interrupted")

        elapsed = time.monotonic() - started
        if not reply:
            logger.warning("llm call returned an empty reply label=%r after %.1fs", label, elapsed)
            raise OpencodeError(
                "El modelo devolvió una respuesta vacía. Esto suele significar que la "
                "petición upstream fue rechazada. Reintenta o prueba otro modelo con --model.",
                code="llm_empty_reply",
                details="The model returned an empty reply.",
            )
        logger.debug(
            "llm call ok label=%r duration=%.2fs prompt_chars=%d reply_chars=%d",
            label, elapsed, len(text), len(reply),
        )
        return reply

    def _raise_call_failed(self, label: str, started: float, detail: str) -> NoReturn:
        logger.warning("llm call failed label=%r after %.1fs: %s", label, time.monotonic() - started, detail)
        raise OpencodeError(
            f"Falló la llamada al modelo: {detail}. Comprueba el nombre del modelo "
            f"('{self.model}') y tus credenciales de opencode, y reintenta.",
            code="llm_call_failed",
            details=detail,
        )

    def open_session(self, label: str) -> OpencodeSession:
        """Create a persistent session. ``label`` is a persona slug (for logs)."""
        return OpencodeSession(self, self._create_raw_session(label), label)

    def one_shot(self, prompt: str) -> str:
        """Run a single throwaway prompt, used by the casting and briefing steps."""
        session_id = self._create_raw_session("one_shot")
        try:
            return self.send(session_id, prompt, label="one_shot")
        finally:
            try:
                if self._http is not None:
                    self._http.request("DELETE", f"/api/session/{session_id}", timeout=10.0)
            except Exception as exc:  # the server is closed with the runtime anyway
                logger.debug("could not delete the one_shot session: %s", exc)
