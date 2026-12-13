"""The only module that imports the opencode SDK: the real ``LLMRuntime``.

Two environment facts shape this module:

1. The SDK spawns ``opencode serve`` with ``OPENCODE_CONFIG_CONTENT`` set from the
   ``config`` argument. We inject a dedicated agent there and make it the default
   agent. Without that override the host's configured default agent is used, and
   any extra key on that agent block (for example ``__managed_by``) is forwarded
   to the upstream provider, which rejects the request with HTTP 400.
2. ``Session.prompt`` returns an assistant message whose ``content`` is EMPTY when
   the upstream call fails. It does not raise. Every call therefore validates that
   text came back and surfaces a readable error instead of silently continuing.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from ..config import DEFAULT_MODEL, AppConfig, load_config
from ..errors import LLMError

try:  # A missing SDK must not break module import; any other failure must surface.
    from opencode import Opencode
except ImportError:  # pragma: no cover - depends on the local environment
    Opencode = None  # type: ignore[assignment,misc]

logger = logging.getLogger(__name__)

__all__ = ["DEFAULT_MODEL", "Opencode", "OpencodeError", "OpencodeRuntime", "OpencodeSession"]

AGENT_NAME = "debate-agent"


class OpencodeError(LLMError, RuntimeError):
    """Raised when a model call cannot produce usable text."""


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


def _message_text(message: Any) -> str:
    """Pull plain text out of a SessionMessage-shaped dict."""
    if not isinstance(message, dict):
        return str(message or "").strip()

    structured = message.get("structured")
    if structured is not None:
        return json.dumps(structured, ensure_ascii=False, default=str)

    chunks: list[str] = []
    for part in message.get("content", []) or []:
        if isinstance(part, dict) and part.get("type") == "text":
            text = part.get("text")
            if text:
                chunks.append(str(text))
    return "\n".join(chunks).strip()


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
            self._raw.abort()
        except Exception as exc:  # pragma: no cover - depends on the server state
            logger.warning("abort failed for session %r: %s", self.label, exc)


class OpencodeRuntime:
    """Owns one opencode server; implements ``llm.port.LLMRuntime``."""

    def __init__(self, model: str | None = None, config: AppConfig | None = None):
        self.config = config or load_config()
        self.model = resolve_model(model)
        self._resolved_model = _split_model(self.model)
        self._ai: Any = None

    def __enter__(self) -> OpencodeRuntime:
        self.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def start(self) -> None:
        if self._ai is not None:
            return
        if Opencode is None:
            raise OpencodeError(
                "Falta un componente del programa (opencode-py). Vuelve a hacer la instalación "
                "(mira LEEME.txt) o pide ayuda a quien te lo instaló.",
                code="llm_sdk_missing",
                details="The opencode SDK package is not installed.",
            )
        try:
            self._ai = Opencode(
                model=self.model,
                config=build_config(self.model),
                client_timeout=self.config.llm_timeout_s,
                server_timeout=self.config.server_timeout_s,
            )
            self._ai.start()
        except Exception as exc:  # pragma: no cover - environment dependent
            self._ai = None
            logger.warning("could not start the opencode server: %s", exc)
            raise OpencodeError(
                f"No se pudo iniciar el servidor de opencode: {exc}. "
                "Comprueba que el binario 'opencode' está en PATH y reintenta.",
                code="llm_start_failed",
                details=str(exc),
            ) from exc
        self._disable_sdk_retries()

    def _disable_sdk_retries(self) -> None:
        """Stop the SDK from re-POSTing a timed-out prompt (it would duplicate it).

        The SDK (opencode-py 0.8.x, pinned below 0.9) exposes no ``max_retries``
        option on ``Opencode``, so the private attribute is set when present.
        """
        client = getattr(self._ai, "client", None)
        if client is not None and hasattr(client, "_max_retries"):
            client._max_retries = 0
            logger.info("opencode SDK retries disabled (client._max_retries = 0)")
        else:
            logger.info("opencode SDK has no _max_retries attribute; retries left as is")

    def close(self) -> None:
        if self._ai is not None:
            try:
                self._ai.close()
            finally:
                self._ai = None

    def send(self, session: Any, text: str, label: str = "") -> str:
        """Send one prompt and return its text, or raise OpencodeError."""
        if self._ai is None:
            self.start()
        started = time.monotonic()
        try:
            message = session.prompt(
                text,
                model=self._resolved_model,
                poll_timeout=self.config.llm_timeout_s,
            )
        except Exception as exc:
            logger.warning(
                "llm call failed label=%r after %.1fs: %s", label, time.monotonic() - started, exc
            )
            raise OpencodeError(
                f"Falló la llamada al modelo: {exc}. Comprueba el nombre del modelo "
                f"('{self.model}') y tus credenciales de opencode, y reintenta.",
                code="llm_call_failed",
                details=str(exc),
            ) from exc

        elapsed = time.monotonic() - started
        reply = _message_text(message)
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

    def open_session(self, label: str) -> OpencodeSession:
        """Create a persistent session. ``label`` is a persona slug (for logs)."""
        if self._ai is None:
            self.start()
        try:
            raw = self._ai.create_session()
        except Exception as exc:  # pragma: no cover - environment dependent
            raise OpencodeError(
                f"No se pudo crear una sesión para '{label}': {exc}. Reintenta.",
                code="llm_start_failed",
                details=str(exc),
            ) from exc
        return OpencodeSession(self, raw, label)

    def one_shot(self, prompt: str) -> str:
        """Run a single throwaway prompt, used by the casting and briefing steps."""
        if self._ai is None:
            self.start()
        try:
            raw = self._ai.create_session()
        except Exception as exc:  # pragma: no cover - environment dependent
            raise OpencodeError(
                f"No se pudo crear una sesión: {exc}. Reintenta.", code="llm_start_failed", details=str(exc)
            ) from exc
        return self.send(raw, prompt, label="one_shot")
