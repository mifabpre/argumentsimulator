"""The interactive debate table: the human orchestrates, agents speak."""

from __future__ import annotations

import sys
from pathlib import Path

from .debate import (
    DebateState,
    aggregate_outcome,
    load_record,
    load_state,
    print_stance_table,
)
from .models import Stance, Vote, display_stance
from .opencode_client import AgentSession, DebateRuntime, OpencodeError

MENU = (
    "\n[n] siguiente              — habla el siguiente agente (round-robin)\n"
    "[ask <slug> <texto>]        — ese agente concreto responde a tu texto\n"
    "[fact <texto>]              — inyecta un nuevo hecho en el contexto compartido\n"
    "[vote]                      — termina la reunión y celebra una votación\n"
    "[close]                     — termina sin votación (resultado: sin consenso)\n"
    "[q]                         — aborta y guarda lo que existe (resultado: abortado)"
)


def _facts_block(state: DebateState) -> str:
    if not state.injected_facts:
        return ""
    facts = "\n".join(f"- {fact}" for fact in state.injected_facts)
    return (
        "CONTEXTO COMPARTIDO — hechos inyectados por el orquestador, ahora visibles para todos:\n"
        f"{facts}\n"
    )


def _previous_speaker_block(state: DebateState) -> str:
    if not state.turns:
        return ""
    last = state.turns[-1]
    persona = state.persona(last.speaker)
    return (
        f"El hablante anterior ({persona.name}, '{last.speaker}') argumentó:\n"
        f"{last.stance.argument}\n"
    )


def _turn_instruction(state: DebateState, slug: str, ask_text: str | None = None) -> str:
    persona = state.persona(slug)
    briefing = state.briefing(slug)
    parts: list[str] = [_facts_block(state)]
    if ask_text is not None:
        parts.append(
            f"El orquestador (la persona que dirige la reunión) te pregunta directamente: {ask_text}"
        )
        parts.append("Responde a esa pregunta en tu personaje. Es tu turno.")
    else:
        parts.append(_previous_speaker_block(state))
        parts.append(
            f"Eres {persona.name}, {persona.archetype}. Es tu turno para hablar. "
            "Avanza el debate desde tus valores, tu conocimiento privado y el brief de la situación."
        )
    parts.append(
        f"Tu postura inicial en esta sesión: '{briefing.initial_stance}' "
        f"(confianza {briefing.initial_confidence}). Actualízala si los argumentos lo justifican."
    )
    return "\n\n".join(part for part in parts if part)


def _run_one_turn(state: DebateState, sessions: dict[str, AgentSession], slug: str, instruction: str) -> None:
    persona = state.persona(slug)
    before = state.current_stances()
    try:
        stance = sessions[slug].turn(instruction)
    except OpencodeError as exc:
        print(f"\n[error] {exc}")
        print("[error] Turno omitido — el debate continúa.")
        return

    turn = state.record_turn(slug, stance)
    print(f"\n=== {persona.name} (`{slug}`) — ronda {turn.round} ===")
    print(f"Postura: {display_stance(stance.stance)} | confianza: {stance.confidence}")
    print(f"Argumento: {stance.argument}")
    if stance.reaction:
        print(f"Reacción: {stance.reaction}")
    print_stance_table(state, before)


def _hold_vote(state: DebateState, sessions: dict[str, AgentSession]) -> None:
    print("\n=== Votación de cierre ===")
    for slug in state.slugs:
        persona = state.persona(slug)
        try:
            vote = sessions[slug].vote()
        except OpencodeError as exc:
            print(f"[error] {exc}")
            vote = Vote(agent=slug, choice="abstencion", note="[falló el voto, se abstuvo]")
        state.record_vote(vote)
        print(f"  {persona.name} (`{slug}`): {display_stance(vote.choice)} — {vote.note}")

    state.outcome = aggregate_outcome(state.votes)
    print("\n=== Resultados de la votación ===")
    print(f"{'agente':<22} | {'elección':<12} | nota")
    print("-" * 60)
    for vote in state.votes:
        print(f"{vote.agent:<22} | {display_stance(vote.choice):<12} | {vote.note}")
    print(f"\nResultado: {state.outcome}")


def run(situation: str, model: str | None = None, replay: str | None = None) -> int:
    """Run the interactive debate, or replay a saved transcript."""
    if replay:
        record = load_record(Path(replay))
        print(record.transcript_md)
        print(f"\n[replay] resultado: {record.outcome}")
        return 0

    state = load_state(situation)

    print(f"\n# Debate: {state.situation_name}")
    print(f"\nReparto ({len(state.slugs)} agentes):")
    for slug in state.slugs:
        persona = state.persona(slug)
        briefing = state.briefing(slug)
        print(
            f"  - {persona.name} ({persona.archetype}): "
            f"'{display_stance(briefing.initial_stance)}' "
            f"confianza={briefing.initial_confidence}"
        )
    print("\nBrief de la situación:")
    print(state.brief)
    input("\nPulsa Enter para empezar el debate...")

    saved_path = None
    try:
        with DebateRuntime(model) as runtime:
            sessions: dict[str, AgentSession] = {}
            for slug in state.slugs:
                persona = state.persona(slug)
                session = runtime.open_session(persona)
                try:
                    session.start(state.briefing(slug), state.brief)
                except OpencodeError as exc:
                    print(f"[error] No se pudo preparar a {persona.name}: {exc}")
                    return 1
                sessions[slug] = session
                print(f"[ready] {persona.name} (`{slug}`)")

            while True:
                print(MENU)
                try:
                    raw = input("\n> ").strip()
                except EOFError:
                    print("\n[input closed — guardando como abortado]")
                    state.outcome = "abortado"
                    saved_path = state.save()
                    break
                if not raw:
                    continue

                parts = raw.split(maxsplit=1)
                command = parts[0].lower()
                argument = parts[1] if len(parts) > 1 else ""

                if command == "n":
                    slug = state.next_speaker()
                    _run_one_turn(state, sessions, slug, _turn_instruction(state, slug))

                elif command == "ask":
                    sub = argument.split(maxsplit=1)
                    if len(sub) < 2:
                        print("[usage] ask <slug> <texto>")
                        continue
                    slug, text = sub[0], sub[1]
                    if slug not in state.briefings:
                        print(f"[error] agente desconocido '{slug}'. Conocidos: {', '.join(state.slugs)}")
                        continue
                    _run_one_turn(state, sessions, slug, _turn_instruction(state, slug, ask_text=text))

                elif command == "fact":
                    if not argument:
                        print("[usage] fact <texto>")
                        continue
                    state.injected_facts.append(argument)
                    print(f"[fact] inyectado en el contexto compartido: {argument}")

                elif command == "vote":
                    _hold_vote(state, sessions)
                    saved_path = state.save()
                    print(f"\n[saved] transcripción escrita en {saved_path}")
                    return 0

                elif command == "close":
                    state.outcome = "sin consenso"
                    saved_path = state.save()
                    print(f"\n[saved] cerrado sin consenso. Transcripción: {saved_path}")
                    return 0

                elif command == "q":
                    state.outcome = "abortado"
                    saved_path = state.save()
                    print(f"\n[saved] abortado. Transcripción: {saved_path}")
                    return 0

                else:
                    print("[error] comando no reconocido. Escribe 'n', 'ask <slug> <texto>', "
                          "'fact <texto>', 'vote', 'close' o 'q'.")

    except KeyboardInterrupt:
        print("\n\n[interrupt] guardando el progreso como abortado...")
        state.outcome = "abortado"
        saved_path = state.save()
        print(f"[saved] abortado. Transcripción: {saved_path}")
        return 130

    if saved_path is not None:
        print(f"\n[saved] transcripción: {saved_path}")
    return 0