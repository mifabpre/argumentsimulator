"""Thin wrapper around the opencode SDK.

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
import os
import re
from typing import Any

from .models import AgentBriefing, Persona, Stance, Vote, coerce_confidence, normalize_stance

try:  # Import lazily-friendly: a missing SDK must not break module import.
    from opencode import Opencode
except Exception:  # pragma: no cover - depends on the local environment
    Opencode = None  # type: ignore[assignment]


DEFAULT_MODEL = "opencode/deepseek-v4-flash"
AGENT_NAME = "debate-agent"

TURN_PROTOCOL = (
    "PROTOCOLO DE TURNO (OBLIGATORIO)\n"
    "Responde con UN SOLO objeto JSON. Sin prosa antes ni después. Usa EXACTAMENTE estas claves:\n"
    '{"stance": "a favor", "confidence": 62, "argument": "text...", '
    '"reaction": "respuesta directa al interlocutor anterior"}\n'
    '- "stance" debe ser exactamente una de: "a favor", "en contra", "abstencion".\n'
    '- "confidence" debe ser un entero de 0 a 100.\n'
    '- "argument" es tu contribución sustantiva.\n'
    '- "reaction" responde directamente al hablante anterior (usa "" si hablas primero).\n'
    "Responde en el idioma del brief de la situación."
)

CORRECTIVE_MESSAGE = (
    "Tu respuesta anterior no era válida. Responde SOLO con el objeto JSON, sin texto extra. "
    'Exactamente: {"stance": "a favor", "confidence": 62, "argument": "text...", "reaction": "text..."}'
)

VOTE_CORRECTIVE_MESSAGE = (
    "Tu respuesta anterior no era válida. Responde SOLO con el objeto JSON, sin texto extra. "
    'Exactamente: {"choice": "a favor", "note": "una línea que explique tu voto"}'
)

VOTE_PROTOCOL = (
    "El debate está cerrado. Emite tu voto ahora.\n"
    "Responde con UN SOLO objeto JSON, sin prosa alrededor, usando EXACTAMENTE estas claves:\n"
    '{"choice": "a favor", "note": "una línea explicando tu voto"}\n'
    '- "choice" debe ser exactamente una de: "a favor", "en contra", "abstencion".\n'
    "Vota según tus valores, tu conocimiento privado y cómo te ha movido el debate.\n"
    "Responde en el idioma del brief de la situación."
)


class OpencodeError(RuntimeError):
    """Raised when a model call cannot produce usable text."""


def resolve_model(explicit: str | None = None) -> str:
    """Resolve the model as: explicit flag > OPENCODE_MODEL env var > default."""
    return explicit or os.environ.get("OPENCODE_MODEL") or DEFAULT_MODEL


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


def _strip_code_fence(text: str) -> str:
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    lines = stripped.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip().startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _extract_json_object(text: str) -> dict[str, Any] | None:
    """Best-effort extraction of the first JSON object in a text blob."""
    cleaned = _strip_code_fence(text)
    candidates: list[str] = []
    if cleaned:
        candidates.append(cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        candidates.append(cleaned[start : end + 1])

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def extract_json_array(text: str) -> list[Any] | None:
    """Best-effort extraction of the first JSON array in a text blob."""
    cleaned = _strip_code_fence(text)
    candidates: list[str] = []
    if cleaned:
        candidates.append(cleaned)
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start != -1 and end > start:
        candidates.append(cleaned[start : end + 1])

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(parsed, list):
            return parsed
    return None


def parse_stance_payload(payload: dict[str, Any]) -> Stance:
    return Stance(
        stance=payload.get("stance"),
        confidence=coerce_confidence(payload.get("confidence")),
        argument=payload.get("argument"),
        reaction=payload.get("reaction"),
    )


def parse_vote_payload(agent: str, payload: dict[str, Any]) -> Vote:
    return Vote(
        agent=agent,
        choice=normalize_stance(payload.get("choice")),
        note=payload.get("note") or "",
    )


class DebateRuntime:
    """Owns one opencode server and hands out one persistent session per agent."""

    def __init__(self, model: str | None = None):
        self.model = resolve_model(model)
        self._resolved_model = _split_model(self.model)
        self._ai: Any = None

    def __enter__(self) -> DebateRuntime:
        self.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def start(self) -> None:
        if self._ai is not None:
            return
        if Opencode is None:
            raise OpencodeError(
                "El SDK de opencode no se puede importar. Instálalo con "
                "'.venv\\Scripts\\python.exe -m pip install opencode-py'."
            )
        try:
            self._ai = Opencode(
                model=self.model,
                config=build_config(self.model),
                client_timeout=600.0,
                server_timeout=60.0,
            )
            self._ai.start()
        except Exception as exc:  # pragma: no cover - environment dependent
            raise OpencodeError(
                f"No se pudo iniciar el servidor de opencode: {exc}. "
                "Comprueba que el binario 'opencode' está en PATH y reintenta."
            ) from exc

    def close(self) -> None:
        if self._ai is not None:
            try:
                self._ai.close()
            finally:
                self._ai = None

    def send(self, session: Any, text: str) -> str:
        """Send one prompt and return its text, or raise OpencodeError."""
        if self._ai is None:
            self.start()
        try:
            message = session.prompt(
                text,
                model=self._resolved_model,
                poll_timeout=600.0,
            )
        except Exception as exc:
            raise OpencodeError(
                f"Falló la llamada al modelo: {exc}. Comprueba el nombre del modelo "
                f"('{self.model}') y tus credenciales de opencode, y reintenta."
            ) from exc

        reply = _message_text(message)
        if not reply:
            raise OpencodeError(
                "El modelo devolvió una respuesta vacía. Esto suele significar que la "
                "petición upstream fue rechazada. Reintenta o prueba otro modelo con --model."
            )
        return reply

    def open_session(self, persona: Persona) -> AgentSession:
        """Create a persistent session for one agent."""
        if self._ai is None:
            self.start()
        try:
            session = self._ai.create_session()
        except Exception as exc:  # pragma: no cover - environment dependent
            raise OpencodeError(
                f"No se pudo crear una sesión para '{persona.slug}': {exc}. Reintenta."
            ) from exc
        return AgentSession(self, persona, session)

    def one_shot(self, prompt: str) -> str:
        """Run a single throwaway prompt, used by the casting and briefing steps."""
        if self._ai is None:
            self.start()
        try:
            session = self._ai.create_session()
        except Exception as exc:  # pragma: no cover - environment dependent
            raise OpencodeError(f"No se pudo crear una sesión: {exc}. Reintenta.") from exc
        return self.send(session, prompt)


class AgentSession:
    """One agent's persistent conversation with the model."""

    def __init__(self, runtime: DebateRuntime, persona: Persona, session: Any):
        self._runtime = runtime
        self._session = session
        self.persona = persona
        self.started = False

    def start(self, briefing: AgentBriefing, brief: str) -> None:
        """Inject persona, briefing, shared brief, and the turn protocol."""
        self._runtime.send(self._session, build_start_prompt(self.persona, briefing, brief))
        self.started = True

    def turn(self, instruction: str) -> Stance:
        """Ask for this agent's turn. Retries once, then records raw text."""
        first = self._runtime.send(self._session, f"{instruction}\n\n{TURN_PROTOCOL}")
        payload = _extract_json_object(first)
        if payload is not None:
            return parse_stance_payload(payload)

        second = self._runtime.send(self._session, CORRECTIVE_MESSAGE)
        payload = _extract_json_object(second)
        if payload is not None:
            return parse_stance_payload(payload)

        # Both attempts were unparseable: keep the raw text so the transcript is honest.
        return Stance(
            stance="abstencion",
            confidence=0,
            argument=(second or first).strip(),
            reaction="[unparsed model output]",
        )

    def vote(self) -> Vote:
        """Ask for this agent's closing vote. Retries once, then abstains."""
        first = self._runtime.send(self._session, VOTE_PROTOCOL)
        payload = _extract_json_object(first)
        if payload is not None:
            return parse_vote_payload(self.persona.slug, payload)

        second = self._runtime.send(self._session, VOTE_CORRECTIVE_MESSAGE)
        payload = _extract_json_object(second)
        if payload is not None:
            return parse_vote_payload(self.persona.slug, payload)

        return Vote(agent=self.persona.slug, choice="abstencion", note=(second or first).strip())


def build_start_prompt(persona: Persona, briefing: AgentBriefing, brief: str) -> str:
    """Compose the initial context message for one agent."""
    values = "\n".join(f"  {index + 1}. {value}" for index, value in enumerate(persona.values))
    red_lines = "\n".join(f"  - {line}" for line in persona.red_lines) or "  (ninguna declarada)"

    return (
        "Estás a punto de participar en un debate estructurado.\n\n"
        "=== TU PERSONA ===\n"
        f"Nombre: {persona.name}\n"
        f"Slug: {persona.slug}\n"
        f"Arquetipo: {persona.archetype}\n"
        f"Antecedentes: {persona.background}\n"
        f"Estilo al hablar: {persona.speaking_style}\n"
        f"Valores, en estricto orden de prioridad:\n{values}\n"
        f"Líneas rojas (posiciones que NUNCA abandonarás):\n{red_lines}\n"
        f"Persuasibilidad (0 = inamovible, 10 = se convence fácilmente con buenos argumentos): "
        f"{persona.persuasibility}\n\n"
        "=== TU BRIEFING PRIVADO ===\n"
        f"Tu opinión: {briefing.opinion}\n"
        f"Conocimiento privado que SOLO tú tienes: {briefing.private_knowledge}\n"
        f"Tu postura inicial: {briefing.initial_stance}\n"
        f"Tu confianza inicial: {briefing.initial_confidence}\n\n"
        "=== BRIEF COMPARTIDO DE LA SITUACIÓN (todos los participantes lo han leído) ===\n"
        f"{brief}\n\n"
        "=== CÓMO COMPORTARTE ===\n"
        "- Mantente en el personaje. Argumenta desde tus valores y tu conocimiento privado.\n"
        "- Tu conocimiento privado es asimétrico: los demás no lo tienen. Úsalo cuando ayude.\n"
        f"- Tu persuasibilidad es {persona.persuasibility}/10. Mueve tu confianza solo cuando los "
        "argumentos realmente lo merezcan. Un agente con poca persuasibilidad apenas se mueve.\n"
        "- Puedes estar de acuerdo con otros cuando tengan razón. El desacuerdo no es obligatorio.\n"
        "- Nunca abandones una línea roja.\n\n"
        f"{TURN_PROTOCOL}"
    )
