"""Briefing: build each agent's private opinion from persona + shared brief + private knowledge."""

from __future__ import annotations

import json

from . import brief_path, opinions_path, private_dir, situation_dir
from .cast_generator import load_all_personas, load_persona
from .models import AgentBriefing, display_stance
from .opencode_client import DebateRuntime, OpencodeError, _extract_json_object

BRIEFING_PROMPT = """Estás preparando a {name} para un debate.

=== TU PERSONA ===
Slug: {slug}
Arquetipo: {archetype}
Antecedentes: {background}
Valores en estricto orden de prioridad:
{values}
Líneas rojas (nunca abandonar): {red_lines}
Estilo al hablar: {speaking_style}
Persuasibilidad: {persuasibility}/10

=== BRIEF COMPARTIDO DE LA SITUACIÓN ===
{brief}

=== CONOCIMIENTO PRIVADO (solo {name} lo tiene) ===
{private_knowledge}

Produce el briefing privado de este agente:
- "opinion": UN párrafo con la posición considerada de este agente sobre la
  situación, argumentada desde sus valores, sus líneas rojas y su conocimiento
  privado.
- "initial_stance": su postura inicial. Debe ser exactamente una de "a favor",
  "en contra", "abstencion".
- "initial_confidence": entero de 0 a 100 que expresa con cuánta confianza abre
  el debate.

Devuelve UN objeto JSON y NADA más, con EXACTAMENTE estas claves:
{{"opinion": "un párrafo", "initial_stance": "a favor", "initial_confidence": 72}}

Responde en el idioma del brief de la situación."""


def _read_private(situation: str, slug: str) -> str:
    target = private_dir(situation) / f"{slug}.md"
    if not target.exists():
        raise OpencodeError(
            f"No hay archivo de conocimiento privado para '{slug}' en {target}. "
            f"Ejecuta 'situation init --name {situation}' incluyendo este agente."
        )
    return target.read_text(encoding="utf-8").strip()


def _parse_briefing(raw: str, persona) -> AgentBriefing:
    payload = _extract_json_object(raw)
    if payload is None:
        raise OpencodeError(
            f"El modelo no devolvió un JSON de briefing válido para '{persona.slug}'. Reintenta."
        )
    return AgentBriefing(
        persona=persona,
        opinion=payload.get("opinion") or "",
        private_knowledge=payload.get("private_knowledge") or "",
        initial_stance=payload.get("initial_stance"),
        initial_confidence=payload.get("initial_confidence"),
    )


def build(situation: str, agents: list[str] | None = None, model: str | None = None) -> list[AgentBriefing]:
    """Build opinions.json for a situation. One LLM call per agent."""
    situation_path = situation_dir(situation)
    if not situation_path.exists():
        raise OpencodeError(
            f"La situación '{situation}' no existe. "
            f"Ejecuta 'situation init --name {situation}' primero."
        )
    brief_file = brief_path(situation)
    if not brief_file.exists():
        raise OpencodeError(f"No hay brief.md para la situación '{situation}'.")

    brief = brief_file.read_text(encoding="utf-8").strip()

    if agents:
        personas = {slug: load_persona(slug) for slug in agents}
    else:
        personas = load_all_personas()
    if not personas:
        raise OpencodeError(
            f"No hay personajes disponibles. Ejecuta 'cast generate' primero, "
            "o pasa --agents a,b,c."
        )

    briefings: list[AgentBriefing] = []
    with DebateRuntime(model) as runtime:
        for slug in sorted(personas):
            persona = personas[slug]
            private_knowledge = _read_private(situation, slug)
            prompt = BRIEFING_PROMPT.format(
                name=persona.name,
                slug=persona.slug,
                archetype=persona.archetype,
                background=persona.background,
                values="\n".join(f"  {i + 1}. {v}" for i, v in enumerate(persona.values)),
                red_lines="; ".join(persona.red_lines) or "(ninguna declarada)",
                speaking_style=persona.speaking_style,
                persuasibility=persona.persuasibility,
                brief=brief,
                private_knowledge=private_knowledge,
            )
            try:
                raw = runtime.one_shot(prompt)
                briefing = _parse_briefing(raw, persona)
            except OpencodeError as exc:
                # Keep a degraded briefing so the pipeline survives a single failure.
                briefing = AgentBriefing(
                    persona=persona,
                    opinion=f"[briefing failed: {exc}]",
                    private_knowledge=private_knowledge,
                    initial_stance="abstencion",
                    initial_confidence=50,
                )
                print(f"[briefing] AVISO: {exc}")
            briefing.private_knowledge = private_knowledge
            briefings.append(briefing)
            print(
                f"[briefing] {persona.slug}: postura inicial "
                f"'{display_stance(briefing.initial_stance)}' "
                f"confianza={briefing.initial_confidence}"
            )

    opinions_path(situation).write_text(
        json.dumps([b.model_dump(mode="json") for b in briefings], ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    print(f"[briefing] escritos {len(briefings)} briefing(s) en {opinions_path(situation)}")
    return briefings


def load_briefings(situation: str) -> list[AgentBriefing]:
    target = opinions_path(situation)
    if not target.exists():
        raise OpencodeError(
            f"No hay opinions.json para la situación '{situation}'. Ejecuta 'briefing build' primero."
        )
    data = json.loads(target.read_text(encoding="utf-8"))
    return [AgentBriefing.model_validate(item) for item in data]


def show(situation: str) -> None:
    briefings = load_briefings(situation)
    print(f"Situación: {situation}")
    for briefing in briefings:
        persona = briefing.persona
        print("\n" + "=" * 60)
        print(f"{persona.name} ({persona.archetype}) — postura inicial: "
              f"'{display_stance(briefing.initial_stance)}' "
              f"confianza={briefing.initial_confidence}")
        print(f"Valores: {', '.join(persona.values)}")
        print(f"Líneas rojas: {', '.join(persona.red_lines) or '(ninguna)'}")
        print(f"Opinión: {briefing.opinion}")
        print(f"Conocimiento privado: {briefing.private_knowledge}")