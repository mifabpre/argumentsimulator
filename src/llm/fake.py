"""Scriptable fake LLM runtime. Used by tests; never touches the network."""

from __future__ import annotations

import threading
from collections.abc import Callable

from ..errors import LLMError

ScriptedReply = str | BaseException
Script = dict[str, list[ScriptedReply]] | Callable[[str, str, int], str]

ONE_SHOT_LABEL = "one_shot"
_LATENCY_WAIT_S = 30.0


class FakeSession:
    """A fake persistent session. Replies come from the runtime's script."""

    def __init__(self, runtime: FakeRuntime, label: str):
        self._runtime = runtime
        self.label = label
        self.aborted = False

    def send(self, text: str) -> str:
        return self._runtime._reply(self.label, text)

    def abort(self) -> None:
        self.aborted = True
        self._runtime.abort_count += 1


class FakeRuntime:
    """In-memory ``LLMRuntime``.

    ``script`` is either a ``dict[label, list[str | Exception]]`` whose replies are
    consumed in order (an exception instance, even a ``KeyboardInterrupt``, is raised instead of returned), or a
    callable ``(label, prompt, call_index) -> str`` where ``call_index`` counts the
    calls already made for that label.

    Every call is recorded in ``calls`` as ``(label, prompt)``. If ``latency`` is set,
    each call blocks until the event is set (to test pause behaviour).
    """

    def __init__(self, script: Script | None = None, latency: threading.Event | None = None):
        self.script: Script = script if script is not None else {}
        self.latency = latency
        self.calls: list[tuple[str, str]] = []
        self.started = False
        self.closed = False
        self.abort_count = 0
        self.call_started = threading.Event()  # set when the first call begins (before any latency wait)
        self._lock = threading.Lock()
        self._counts: dict[str, int] = {}

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> None:
        self.started = True
        self.closed = False

    def close(self) -> None:
        self.closed = True
        self.started = False

    def __enter__(self) -> FakeRuntime:
        self.start()
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    # -- sessions ----------------------------------------------------------

    def open_session(self, label: str) -> FakeSession:
        return FakeSession(self, label)

    def one_shot(self, prompt: str) -> str:
        return self._reply(ONE_SHOT_LABEL, prompt)

    # -- internals ---------------------------------------------------------

    def calls_for(self, label: str) -> list[str]:
        """Prompts sent under ``label``, in order."""
        return [prompt for call_label, prompt in self.calls if call_label == label]

    def _reply(self, label: str, prompt: str) -> str:
        with self._lock:
            index = self._counts.get(label, 0)
            self._counts[label] = index + 1
            self.calls.append((label, prompt))
        self.call_started.set()
        if self.latency is not None and not self.latency.wait(_LATENCY_WAIT_S):
            raise LLMError("FakeRuntime: la latencia simulada no se liberó a tiempo.")

        if callable(self.script):
            return self.script(label, prompt, index)

        replies = self.script.get(label)
        if replies is None or index >= len(replies):
            raise LLMError(f"FakeRuntime: no hay respuesta guionizada para '{label}' (llamada {index + 1}).")
        reply = replies[index]
        if isinstance(reply, BaseException):
            raise reply
        return reply


_DEMO_MIN_TURNS = 5

DEMO_BANNER = "MODO DEMO: respuestas simuladas sin modelo real; nada de lo que ves es una opinión de un modelo."

# (slug, name, archetype, values, persuasibility, assertiveness, verbosity, emotionality, style)
_DEMO_CAST = (
    ("demo-ines", "Inés (demo)", "jurista", ["legalidad", "seguridad", "orden"], 3, 7, 5, 2, "authority"),
    ("demo-marcos", "Marcos (demo)", "ingeniero", ["eficiencia", "datos", "progreso"], 7, 5, 4, 3, "logical"),
    ("demo-olga", "Olga (demo)", "ecologista", ["naturaleza", "futuro", "comunidad"], 2, 8, 6, 8, "ethical"),
    ("demo-pablo", "Pablo (demo)", "agricultor", ["tierra", "familia", "tradición"], 5, 4, 7, 6, "anecdotal"),
    ("demo-rita", "Rita (demo)", "sindicalista", ["justicia", "empleo", "solidaridad"], 4, 8, 6, 7, "ethical"),
    ("demo-saul", "Saúl (demo)", "inversor", ["libertad", "beneficio", "riesgo"], 8, 6, 3, 2, "logical"),
    ("demo-tania", "Tania (demo)", "teóloga", ["dignidad", "memoria", "compasión"], 6, 3, 8, 7, "authority"),
    ("demo-uri", "Uri (demo)", "activista", ["transparencia", "participación", "cambio"], 5, 9, 5, 9, "anecdotal"),
)
_DEMO_STANCES = (("a favor", 78), ("en contra", 71), ("abstencion", 55), ("a favor", 64), ("en contra", 83))


def _demo_persona(index: int) -> dict[str, object]:
    slug, name, archetype, values, persuasibility, assertiveness, verbosity, emotionality, style = _DEMO_CAST[
        index % len(_DEMO_CAST)
    ]
    round_no = index // len(_DEMO_CAST) + 1
    suffix = f"-{round_no}" if round_no > 1 else ""
    return {
        "slug": f"{slug}{suffix}",
        "name": name if round_no == 1 else f"{name} {round_no}",
        "archetype": archetype,
        "description": f"Personaje de demostración ({archetype}). No procede de un modelo real.",
        "values": values,
        "speaking_style": "frases cortas de demostración",
        "red_lines": [f"Nunca renunciar a {values[0]}"],
        "background": "Personaje inventado para la demostración sin conexión.",
        "persuasibility": persuasibility,
        "assertiveness": assertiveness,
        "verbosity": verbosity,
        "emotionality": emotionality,
        "argument_style": style,
        "demo": True,
    }


class DemoScript:
    """Canned, plausible replies for ``debate run --fake`` (a development aid, no network).

    Every agent keeps its stance, slowly loses confidence, and asks to end the discussion
    from its fifth turn of each discussion on (the default minimum), so discussions finish
    by agreement right after the minimum. It recognizes the
    kind of prompt by the headers the engine writes (see ``llm.prompts``).
    """

    def __init__(self) -> None:
        self._turns: dict[str, int] = {}
        self._position: dict[str, tuple[str, int]] = {}
        self._briefings = 0

    def _pre_debate(self, prompt: str) -> str | None:
        """Canned replies for the cast, persona-proposal and briefing prompts (``None``: none of them)."""
        import json
        import re

        match = re.search(r"Diseña (\d+) participantes de debate", prompt)
        if match:
            return json.dumps([_demo_persona(i) for i in range(int(match.group(1)))], ensure_ascii=False)
        marker = "=== DESCRIPCIÓN DEL USUARIO ==="
        if marker in prompt:
            description = prompt.split(marker, 1)[1].partition("Requisitos:")[0].strip()
            draft = _demo_persona(0)
            draft.update(
                slug="demo-propuesta",
                name="Propuesta (demo)",
                archetype="personaje descrito por el usuario",
                description=description[:300] or str(draft["description"]),
            )
            return json.dumps(draft, ensure_ascii=False)
        if "Produce el briefing privado de este agente" in prompt:
            stance, confidence = _DEMO_STANCES[self._briefings % len(_DEMO_STANCES)]
            self._briefings += 1
            return json.dumps(
                {
                    "opinion": "Opinión de demostración: postura simulada, sin modelo real.",
                    "initial_stance": stance,
                    "initial_confidence": confidence,
                },
                ensure_ascii=False,
            )
        return None

    @staticmethod
    def _relations_proposal(prompt: str) -> str:
        """One valid relation between the first two agents listed in the proposal prompt."""
        import json
        import re

        roster = prompt.rsplit("=== PERSONAJES", 1)[-1]  # only the personas section, not the brief
        slugs = re.findall(r"^- (\S+) \(", roster, flags=re.MULTILINE)
        if len(slugs) < 2:
            return "[]"
        return json.dumps(
            [
                {
                    "source": slugs[0],
                    "target": slugs[1],
                    "kind": "distrusts",
                    "note": "Relación de demostración: desconfianza simulada, sin modelo real.",
                }
            ],
            ensure_ascii=False,
        )

    def __call__(self, label: str, prompt: str, index: int) -> str:
        import json
        import re

        from . import prompts

        if prompt == prompts.HEALTH_CHECK_PROMPT:
            return "ok"
        if prompt.startswith(prompts.RELATIONS_PROPOSAL_HEADER):
            return self._relations_proposal(prompt)
        if prompt.startswith(prompts.INTERVIEW_HEADER):
            return "listo"
        if prompt.startswith(prompts.INTERVIEW_QUESTION_HEADER):
            return json.dumps(
                {"answer": f"Respuesta de entrevista de demostración de {label}.", "red_line": None},
                ensure_ascii=False,
            )

        pre_debate = self._pre_debate(prompt)
        if pre_debate is not None:
            return pre_debate
        if prompts.PRIMING_HEADER in prompt:
            match = re.search(r"Tu postura inicial: (.+)\nTu confianza inicial: (\d+)", prompt)
            if match:
                self._position[label] = (match.group(1).strip(), int(match.group(2)))
            return "listo"
        stance, confidence = self._position.get(label, ("abstencion", 50))
        if prompts.VOTE_HEADER in prompt:
            return json.dumps(
                {"choice": stance, "confidence": confidence, "note": f"Voto de demostración de {label}"}
            )
        if prompts.ASK_HEADER in prompt:
            return json.dumps({"answer": f"Respuesta de demostración de {label}."})

        match = re.search(r"Tu posición actual: (.+?), confianza (\d+)", prompt)
        if match:
            stance, confidence = match.group(1).strip(), int(match.group(2))
        # A new private discussion starts with the first-turn header: count per discussion.
        if prompts.FIRST_TURN_HEADER in prompt:
            self._turns[label] = 0
        count = self._turns.get(label, 0) + 1
        self._turns[label] = count
        confidence = max(confidence - 6, 5) if count >= 3 else confidence
        self._position[label] = (stance, confidence)
        return json.dumps(
            {
                "stance": stance,
                "confidence": confidence,
                "argument": f"Argumento de demostración {count} de {label}.",
                "reaction": "" if count == 1 else "Respondo a lo que acabas de decir.",
                "wants_to_end": count >= _DEMO_MIN_TURNS,
                "red_line": None,
            }
        )


def demo_runtime() -> FakeRuntime:
    """A ``FakeRuntime`` that plays a whole debate with canned replies."""
    return FakeRuntime(DemoScript())
