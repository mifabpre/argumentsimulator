"""Exact replay: rebuild a debate from its event log (or its record) without any LLM.

``view_from_events`` and ``view_from_record`` produce the same ``ReplayView`` for a
finished debate, and ``render_view`` turns it into text, so the three ways to look at a
debate (live log, record, replay) agree. Also holds the one-line event descriptions that
every renderer shares.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from ..domain.debate import DebateRecord, Outcome, Question, RoundInfo, Turn, Vote
from ..domain.events import Event
from ..domain.stance import display_stance

STATUS_ES = {
    "running": "interrumpido",
    "paused": "interrumpido",
    "voting": "interrumpido",
    "completed": "completado",
    "closed": "cerrado",
    "interrupted": "interrumpido",
    "failed": "fallido",
}
END_REASON_ES = {
    "min_turns": "turnos mínimos cumplidos",
    "agreement": "ambos quisieron terminar",
    "moderator": "el moderador",
    "error": "errores repetidos",
    "vote": "el moderador pidió votar",
    "close": "el moderador cerró el debate",
    "interrupted": "el debate se interrumpió",
}


@dataclass
class ReplayDiscussion:
    discussion_id: str
    round: int
    agents: tuple[str, str]
    opener: str = ""
    end_reason: str | None = None


@dataclass
class ReplayView:
    debate_id: str = ""
    situation: str = ""
    run_id: str = ""
    model: str = ""
    demo: bool = False
    status: str = "running"
    agents: list[dict[str, str]] = field(default_factory=list)
    rounds: list[RoundInfo] = field(default_factory=list)
    discussions: list[ReplayDiscussion] = field(default_factory=list)
    turns: list[Turn] = field(default_factory=list)
    facts: list[str] = field(default_factory=list)
    questions: list[Question] = field(default_factory=list)
    votes: list[Vote] = field(default_factory=list)
    outcome: Outcome | None = None

    def names(self) -> dict[str, str]:
        return {a["slug"]: a["name"] for a in self.agents}


# ---------------------------------------------------------------------------- builders


def view_from_record(record: DebateRecord) -> ReplayView:
    return ReplayView(
        debate_id=record.debate_id,
        situation=record.situation_slug,
        run_id=record.run_id,
        model=record.model,
        demo=record.demo or record.model == "demo",
        status=record.status,
        agents=[
            {"slug": slug, "name": persona.name, "archetype": persona.archetype}
            for slug, persona in record.personas.items()
        ],
        rounds=[RoundInfo(round=r.round, pairs=list(r.pairs), waiting=r.waiting) for r in record.rounds],
        discussions=[
            ReplayDiscussion(d.discussion_id, d.round, tuple(d.agents), d.opener, d.end_reason)  # type: ignore[arg-type]
            for d in record.discussions
        ],
        turns=list(record.turns),
        facts=[f.text for f in record.facts],
        questions=list(record.questions),
        votes=list(record.votes),
        outcome=record.outcome,
    )


def view_from_events(events: Iterable[Event]) -> ReplayView:
    view = ReplayView()
    by_id: dict[str, ReplayDiscussion] = {}
    for event in events:
        kind = event.type.value
        data = event.data
        if kind == "debate_started":
            view.debate_id = data.get("debate_id", "")
            view.situation = data.get("situation", "")
            view.run_id = data.get("run_id", "")
            view.model = data.get("model", "")
            view.demo = view.model == "demo"
            view.agents = [
                {"slug": a["slug"], "name": a["name"], "archetype": a["archetype"]} for a in data["agents"]
            ]
        elif kind == "round_started":
            view.rounds.append(
                RoundInfo(
                    round=data["round"],
                    pairs=[tuple(p) for p in data["pairs"]],  # type: ignore[misc]
                    waiting=data.get("waiting"),
                )
            )
        elif kind == "discussion_started":
            discussion = ReplayDiscussion(
                data["discussion_id"], data["round"], tuple(data["agents"]), data.get("opener", "")  # type: ignore[arg-type]
            )
            by_id[discussion.discussion_id] = discussion
            view.discussions.append(discussion)
        elif kind == "discussion_ended":
            by_id[data["discussion_id"]].end_reason = data["reason"]
        elif kind == "discussion_reopened":
            by_id[data["discussion_id"]].end_reason = None
        elif kind == "turn_finished":
            view.turns.append(Turn.model_validate(data["turn"]))
        elif kind == "fact_injected":
            view.facts.append(data["fact"]["text"])
        elif kind in ("question_answered", "question_failed"):
            view.questions.append(Question.model_validate(data["question"]))
        elif kind in ("vote_cast", "vote_failed"):
            view.votes.append(Vote.model_validate(data["vote"]))
        elif kind == "outcome_decided":
            view.outcome = Outcome.model_validate(data["outcome"])
        elif kind == "saved":
            view.status = data.get("status", view.status)
    return view


# ---------------------------------------------------------------------------- rendering


def _md_cell(value: object) -> str:
    text = str(value).replace("\\", "\\\\").replace("|", "\\|")
    return text.replace("\r\n", "<br>").replace("\r", "<br>").replace("\n", "<br>")


def _stance(stance: str | None, confidence: int | None) -> str:
    if stance is None:
        return "sin postura"
    return f"{display_stance(stance)} {confidence}"


def _turn_block(turn: Turn, names: dict[str, str]) -> list[str]:
    speaker = names.get(turn.agent, turn.agent)
    marks = []
    if turn.capped:
        marks.append(f"limitado (pidió {_stance(turn.raw_stance, turn.raw_confidence)})")
    if turn.truncated:
        marks.append("argumento recortado")
    if turn.wants_to_end:
        marks.append("quiere terminar")
    suffix = f" [{'; '.join(marks)}]" if marks else ""
    lines = [
        f"- **{speaker}** (`{turn.agent}`) — {_stance(turn.stance, turn.confidence)}{suffix}",
        f"  Argumento: {turn.argument}",
    ]
    if turn.reaction:
        lines.append(f"  Reacción: {turn.reaction}")
    for flag in turn.red_line_flags:
        where = f"línea roja {flag.index}: {flag.text}" if flag.index else "línea roja (número no válido)"
        lines.append(f"  ⚑ {where} — {flag.explanation}")
    return lines


def render_view(view: ReplayView) -> str:
    """Markdown text of a debate; identical for a record and for its event log."""
    names = view.names()
    lines: list[str] = [
        f"# Debate: {view.situation} ({view.debate_id})",
        "",
        f"- Estado: {STATUS_ES.get(view.status, view.status)}",
        f"- Ejecución: {view.run_id} · Modelo: {view.model}",
        *(["- **MODO DEMO**: respuestas simuladas, no es un modelo real."] if view.demo else []),
        f"- Resultado: **{view.outcome.label if view.outcome and view.outcome.label else 'sin resultado'}**",
        "",
        "## Participantes",
        "",
    ]
    for agent in view.agents:
        lines.append(f"- {agent['name']} (`{agent['slug']}`): {agent['archetype']}")
    lines.append("")

    for info in view.rounds:
        lines.append(f"## Ronda {info.round}")
        lines.append("")
        pairs = ", ".join(f"{names.get(a, a)} y {names.get(b, b)}" for a, b in info.pairs)
        lines.append(f"Parejas: {pairs}")
        if info.waiting:
            lines.append(f"Espera: {names.get(info.waiting, info.waiting)}")
        lines.append("")
        for discussion in (d for d in view.discussions if d.round == info.round):
            a, b = discussion.agents
            ended = END_REASON_ES.get(discussion.end_reason or "", "sin terminar")
            lines.append(f"### {discussion.discussion_id}: {names.get(a, a)} y {names.get(b, b)} (fin: {ended})")
            lines.append("")
            for turn in (t for t in view.turns if t.discussion_id == discussion.discussion_id):
                lines.extend(_turn_block(turn, names))
            lines.append("")

    plenary = [t for t in view.turns if t.kind == "plenary"]
    if plenary:
        lines.extend(["## Pleno", ""])
        for turn in plenary:
            lines.extend(_turn_block(turn, names))
        lines.append("")

    if view.facts:
        lines.extend(["## Hechos del moderador", ""])
        lines.extend(f"{i}. {text}" for i, text in enumerate(view.facts, start=1))
        lines.append("")
    if view.questions:
        lines.extend(["## Preguntas del moderador", ""])
        for question in view.questions:
            answer = question.answer if question.status == "ok" else "(sin respuesta)"
            lines.append(f"- A `{question.agent}`: {question.text}\n  Respuesta: {answer}")
        lines.append("")

    if view.votes:
        lines.extend(["## Votos", "", "| Agente | Voto | Confianza | Nota |", "| --- | --- | --- | --- |"])
        for vote in view.votes:
            if vote.status != "ok" or vote.choice is None:
                lines.append(f"| {_md_cell(vote.agent)} | sin respuesta | - | - |")
            else:
                conf = "-" if vote.confidence is None else vote.confidence
                lines.append(
                    f"| {_md_cell(vote.agent)} | {display_stance(vote.choice)} | {conf} | {_md_cell(vote.note)} |"
                )
        lines.append("")
    if view.outcome is not None:
        counts = ", ".join(f"{k}: {v}" for k, v in view.outcome.counts.items())
        lines.append(f"**Resultado: {view.outcome.label}** ({counts})")
        if view.outcome.weighted:
            weighted = ", ".join(f"{k}: {v}" for k, v in view.outcome.weighted.items())
            lines.append(f"Recuento ponderado por confianza (solo informativo): {weighted}")
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------- one-line events


def conversation_label(discussion_id: str, names: dict[str, str], pairs: dict[str, tuple[str, str]] | None) -> str:
    """``Conversación 1 (Elena y Marcus)`` for a discussion id such as ``R1-P1`` (the id itself never shows)."""
    number = discussion_id.rsplit("-P", 1)[-1] if "-P" in discussion_id else discussion_id
    pair = (pairs or {}).get(discussion_id)
    if pair is None:
        return f"Conversación {number}"
    return f"Conversación {number} ({names.get(pair[0], pair[0])} y {names.get(pair[1], pair[1])})"


def describe_event(
    event: Event, names: dict[str, str], pairs: dict[str, tuple[str, str]] | None = None
) -> str | None:
    """A Spanish line for ``event`` (``None`` for events that carry nothing to show).

    ``pairs`` maps a discussion id to its two characters. It is filled from the ``discussion_started``
    events, so a caller that feeds the events in order gets ``Conversación 1 (Elena y Marcus)``.
    """
    d: dict[str, Any] = event.data
    who = lambda slug: names.get(slug, slug)  # noqa: E731
    talk = lambda discussion_id: conversation_label(discussion_id, names, pairs)  # noqa: E731
    kind = event.type.value
    if kind == "debate_started":
        agents = ", ".join(f"{a['name']} ({_stance(a['stance'], a['confidence'])})" for a in d["agents"])
        demo = "[MODO DEMO: respuestas simuladas] " if d.get("model") == "demo" else ""
        return f"{demo}Debate iniciado. Participantes: {agents}"
    if kind == "session_priming_started":
        return f"{who(d['agent'])} se prepara..."
    if kind == "session_ready":
        return f"{who(d['agent'])} está listo."
    if kind == "session_failed":
        return f"{who(d['agent'])} no pudo prepararse. Esto casi siempre es un problema de conexión con la IA."
    if kind == "round_started":
        pairs = "; ".join(f"{who(a)} y {who(b)}" for a, b in d["pairs"])
        waiting = f" Espera: {who(d['waiting'])}." if d.get("waiting") else ""
        return f"\n== Ronda {d['round']} == Parejas: {pairs}.{waiting}"
    if kind == "pairing_note":
        return f"Aviso: {d['note']}."
    if kind == "discussion_started":
        if pairs is not None:
            pairs[d["discussion_id"]] = (d["agents"][0], d["agents"][1])
        return f"{talk(d['discussion_id'])} empieza en privado (abre {who(d['opener'])})."
    if kind == "turn_finished":
        t = d["turn"]
        marks = []
        if t.get("capped"):
            marks.append("limitado")
        if t.get("truncated"):
            marks.append("recortado")
        if t.get("wants_to_end"):
            marks.append("quiere terminar")
        extra = f" ({', '.join(marks)})" if marks else ""
        return (
            f"{talk(t['discussion_id'])} · {who(t['agent'])}: {_stance(t['stance'], t['confidence'])}{extra}\n"
            f"    {t['argument']}"
        )
    if kind == "turn_failed":
        return f"{talk(d['discussion_id'])} · {who(d['agent'])} no respondió en este turno ({d.get('reason', '')})."
    if kind == "protocol_warning":
        return (
            f"{who(d['agent'])} respondió en un formato que el programa no entendió. "
            "El programa mantuvo su postura anterior."
        )
    if kind == "stance_changed":
        return (
            f"{who(d['agent'])} cambió de postura: {display_stance(d['from_stance'])} → "
            f"{display_stance(d['to_stance'])} ({d['to_confidence']})"
        )
    if kind == "confidence_capped":
        return (
            f"{who(d['agent'])}: movimiento limitado por su persuasibilidad "
            f"(pidió {_stance(d['raw_stance'], d['raw_confidence'])}, se aplica {_stance(d['stance'], d['confidence'])})"
        )
    if kind == "argument_truncated":
        return f"{who(d['agent'])}: argumento recortado a {d['limit']} caracteres."
    if kind == "red_line_flagged":
        flag = d["flag"]
        return f"⚑ LÍNEA ROJA ({who(d['agent'])}): {flag['text'] or '(número no válido)'} — {flag['explanation']}"
    if kind == "end_requested":
        return f"{who(d['agent'])} quiere dejar de hablar en {talk(d['discussion_id'])}."
    if kind == "discussion_ended":
        return f"{talk(d['discussion_id'])} terminó: {END_REASON_ES.get(d['reason'], d['reason'])}."
    if kind == "discussion_reopened":
        return f"{talk(d['discussion_id'])} se reabrió."
    if kind == "extra_turns_granted":
        return f"{talk(d['discussion_id'])}: el moderador da {d['turns']} intervenciones más a cada uno."
    if kind == "round_ended":
        return f"Ronda {d['round']} terminada."
    if kind == "stalemate_detected":
        return f"En la vuelta {d['round']} nadie cambió de idea."
    if kind == "plenary_started":
        return "\n== Pleno == (todos oyen los mismos mensajes)"
    if kind == "plenary_ended":
        return "Pleno terminado."
    if kind == "fact_injected":
        return f"HECHO del moderador (público): {d['fact']['text']}"
    if kind == "question_asked":
        return f"Pregunta del moderador a {who(d['agent'])}: {d['text']}"
    if kind == "question_answered":
        q = d["question"]
        return f"{who(q['agent'])} responde: {q['answer']}"
    if kind == "question_failed":
        return f"{who(d['question']['agent'])} no respondió a la pregunta."
    if kind == "pause_requested":
        return "Pausa solicitada: esperando a que termine el turno en curso..."
    if kind == "paused":
        return "Debate en pausa."
    if kind == "resumed":
        return "Debate reanudado."
    if kind == "step_done":
        return "Paso hecho."
    if kind == "vote_started":
        return "\n== Votación =="
    if kind == "vote_cast":
        v = d["vote"]
        return f"Voto de {who(v['agent'])}: {display_stance(v['choice'])} ({v.get('confidence')}) {v.get('note', '')}".rstrip()
    if kind == "vote_failed":
        return f"{who(d['vote']['agent'])}: sin respuesta (el voto falló)."
    if kind == "outcome_decided":
        outcome = d["outcome"]
        return f"RESULTADO: {outcome['label']}"
    if kind == "debate_closed":
        return "El moderador cerró el debate sin votación."
    if kind == "debate_interrupted":
        return "Debate interrumpido (se guardó lo hecho hasta ahora)."
    if kind == "debate_completed":
        return "Debate completado."
    if kind == "error":
        return f"Error: {d['message']}"
    if kind == "saved":
        return f"Guardado ({d.get('status', '')}): {d.get('path', '')}"
    return None


def event_names(events: Iterable[Event]) -> dict[str, str]:
    """Slug -> display name, from the ``debate_started`` event."""
    for event in events:
        if event.type.value == "debate_started":
            return {a["slug"]: a["name"] for a in event.data["agents"]}
    return {}
