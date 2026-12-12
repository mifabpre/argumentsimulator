"""Persona test interview use cases.

An interview is NOT a debate: it creates no ``DebateRecord``, run, briefing, event or
``llm.jsonl`` entry, and it never writes a persona file. It talks to the persona DRAFT the
user is editing, in one throwaway LLM session. Only ``save_log`` writes a file, and only
when the user asks for it.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..config import DEMO_MODEL, load_config
from ..domain._util import utc_now_iso
from ..domain.debate import DebateConfig
from ..domain.interview import InterviewAnswer, InterviewContext, InterviewLog
from ..domain.persona import Persona, PersonaCheck, check_persona
from ..domain.relations import kind_label
from ..engine.enforcement import max_argument_chars
from ..engine.protocol import parse_interview_answer, red_line_flag
from ..errors import AppError, InvalidInput, LLMError
from ..llm.port import LLMRuntime
from ..llm.prompts import (
    CORRECTIVE_INTERVIEW,
    build_interview_priming_prompt,
    build_interview_question_prompt,
)
from ..storage.interviews import InterviewStore
from ..storage.paths import DataLayout, validate_slug
from ..storage.personas import PersonaStore
from ..storage.runs import RunStore
from ..storage.situations import SituationStore
from ._common import ProgressCallback, notify, resolve_layout

logger = logging.getLogger(__name__)

MIN_QUESTIONS = 1
MAX_QUESTIONS = 3


def interview_label(slug: str) -> str:
    """The LLM session label of an interview with persona ``slug``."""
    return f"interview-{slug}"


def _persona_check(draft: Mapping[str, Any]) -> PersonaCheck:
    try:
        return check_persona(draft)
    except ValidationError as exc:
        raise InvalidInput(f"El personaje no es válido: {exc}") from exc


def check_draft(draft: Mapping[str, Any]) -> PersonaCheck:
    """The runtime-safe persona of a draft plus its issues (the UI shows them; they do not stop an interview)."""
    return _persona_check(draft)


def build_context(
    situation_slug: str,
    agent: str,
    layout: DataLayout | None = None,
) -> InterviewContext:
    """The brief, the agent's OWN private text and its OWN briefing of the current run.

    A failed briefing is omitted and no stance is invented. Nothing of another agent is read.
    """
    layout = resolve_layout(layout)
    situations = SituationStore(layout)
    slug = validate_slug(situation_slug)
    agent = validate_slug(agent)
    situation = situations.get(slug)
    if agent not in situation.agents:
        raise InvalidInput(f"El personaje '{agent}' no forma parte de la situación '{slug}'.")

    context = InterviewContext(
        situation_slug=slug,
        brief=situations.read_brief(slug),
        private=situations.read_private(slug, agent),
    )
    if situation.current_run_id:
        briefing_set = RunStore(layout).load_briefings(slug, situation.current_run_id)
        briefing = briefing_set.briefings.get(agent) if briefing_set is not None else None
        if briefing is not None and briefing.ok:
            context.briefing_opinion = briefing.opinion or None
            context.briefing_stance = briefing.initial_stance
            context.briefing_confidence = briefing.initial_confidence
    context.relations = _own_relations(layout, situations, slug, agent, situation.agents)
    return context


def _own_relations(
    layout: DataLayout, situations: SituationStore, slug: str, agent: str, agents: list[str]
) -> list[dict[str, str]]:
    """The relations ``agent`` holds (never one held by another agent), as plain dicts."""
    held = situations.load_relations(slug).active(agents).held_by(agent)
    if not held:
        return []
    personas = PersonaStore(layout)
    items: list[dict[str, str]] = []
    for relation in held:
        try:
            partner = personas.load(relation.target).persona.name
        except AppError:
            partner = relation.target
        items.append(
            {
                "partner": partner,
                "partner_slug": relation.target,
                "kind": relation.kind.value,
                "kind_es": kind_label(relation.kind),
                "note": relation.note,
            }
        )
    return items


def limits_for(context: InterviewContext | None, layout: DataLayout | None = None) -> DebateConfig:
    """The situation ``debate_defaults`` when the context is on, else ``DebateConfig()``."""
    if context is None or not context.situation_slug:
        return DebateConfig()
    return SituationStore(resolve_layout(layout)).get(context.situation_slug).debate_defaults


def _clean_questions(questions: list[str]) -> list[str]:
    if not MIN_QUESTIONS <= len(questions) <= MAX_QUESTIONS:
        raise InvalidInput(f"Una entrevista lleva entre {MIN_QUESTIONS} y {MAX_QUESTIONS} preguntas.")
    cleaned = [question.strip() if isinstance(question, str) else "" for question in questions]
    if not all(cleaned):
        raise InvalidInput("Las preguntas de la entrevista no pueden estar vacías.")
    return cleaned


def run_interview(
    draft: Mapping[str, Any],
    questions: list[str],
    runtime: LLMRuntime,
    context: InterviewContext | None = None,
    limits: DebateConfig | None = None,
    progress: ProgressCallback | None = None,
) -> list[InterviewAnswer]:
    """Ask 1-3 questions to the persona draft in ONE new session (never reused).

    An invalid reply gets one corrective message; a second invalid reply is a failed
    answer. The service never invents an answer and never judges one. ``limits=None``
    means ``DebateConfig()`` (use ``limits_for`` to get the situation limits).
    """
    cleaned = _clean_questions(questions)
    check = _persona_check(draft)
    persona = check.persona
    config = limits if limits is not None else DebateConfig()
    max_chars = max_argument_chars(persona.verbosity, config)

    session = runtime.open_session(interview_label(persona.slug))
    session.send(build_interview_priming_prompt(persona, max_chars, context))

    total = len(cleaned)
    answers: list[InterviewAnswer] = []
    for number, question in enumerate(cleaned, start=1):
        notify(progress, number, total, persona.slug, "start")
        answer = _ask_one(session, persona, question, max_chars)
        answers.append(answer)
        if answer.status == "failed":
            notify(progress, number, total, persona.slug, "failed")
    # The session is dropped here: it is never used again (the next attempt opens a new one).
    return answers


def _ask_one(session: Any, persona: Persona, question: str, max_chars: int) -> InterviewAnswer:
    failed = InterviewAnswer(question=question, max_chars=max_chars, status="failed")
    try:
        reply = session.send(build_interview_question_prompt(question))
        payload = parse_interview_answer(reply)
        if payload is None:
            reply = session.send(CORRECTIVE_INTERVIEW)
            payload = parse_interview_answer(reply)
    except LLMError as exc:
        failed.error = str(exc)
        return failed
    if payload is None:
        failed.error = "El personaje no devolvió una respuesta válida (ni tras el aviso)."
        return failed
    flag, warning = red_line_flag(persona, payload.red_line)
    return InterviewAnswer(
        question=question,
        answer=payload.answer,
        length=len(payload.answer),
        max_chars=max_chars,
        red_line=flag,
        warnings=[warning] if warning else [],
    )


def save_log(
    draft: Mapping[str, Any],
    answers: list[InterviewAnswer],
    context: InterviewContext | None,
    model: str | None = None,
    layout: DataLayout | None = None,
) -> Path:
    """Write the short log of an interview. Call it only when the user asks for it."""
    layout = resolve_layout(layout)
    check = _persona_check(draft)
    persona = check.persona
    validate_slug(persona.slug)
    config = load_config()
    demo = config.demo
    store = InterviewStore(layout)
    log = InterviewLog(
        interview_id=store.new_interview_id(persona.slug, demo=demo),
        persona_slug=persona.slug,
        created_at=utc_now_iso(),
        model=DEMO_MODEL if demo else (model or config.model),
        demo=demo,
        persona=json.loads(json.dumps(dict(draft), ensure_ascii=False, default=str)),
        persona_issues=[issue.message_es for issue in check.issues]
        + [f"{name}: falta el valor" for name in check.defaulted_fields],
        context_used=context is not None,
        situation_slug=context.situation_slug if context is not None else None,
        answers=list(answers),
    )
    return store.save(log)
