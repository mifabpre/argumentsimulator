"""Persona test interview: ask 1-3 questions to a persona draft and judge the answers by eye.

The screen never saves the persona. It shows each answer next to the draft's parameters and
red lines; code does not judge the answers (no LLM judge, no text heuristics).
"""

from __future__ import annotations

from typing import Any

from rich import box
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from ...domain.interview import InterviewAnswer, InterviewContext
from ...domain.persona import ALL_PARAMS, ARGUMENT_STYLE_ES, Persona
from ...errors import AppError, InvalidInput
from ...services import interview as interview_service
from ...services import situations as situation_service
from .. import scales, texts
from ..console import agent_style
from ..input import Cancelled
from .cast_screen import REVIEW_FIELDS, _edit_one_field, field_from_answer
from .context import Context

MAX_QUESTIONS = interview_service.MAX_QUESTIONS

BANNER = texts.INTERVIEW_INTRO


def _answer_panel(number: int, answer: InterviewAnswer, persona: Persona) -> Panel:
    body = Text()
    if answer.status == "ok":
        body.append(answer.answer)
        body.append(f"\n\nRespuesta de {answer.length} letras (máximo {answer.max_chars})", style="hint")
        flag = answer.red_line
        if flag is not None:
            body.append("\n")
            if flag.index >= 1:
                body.append(f"⚑ Dijo algo que no acepta: {flag.text}", style="warn")
            else:
                body.append("⚑ Dijo algo que no acepta", style="warn")
            if flag.explanation:
                body.append(f"\n  {flag.explanation}", style="hint")
        for warning in answer.warnings:
            body.append(f"\n! {warning}", style="hint")
    else:
        body.append("No respondió.", style="err")
    title = Text(f"Pregunta {number}: ")
    title.append(answer.question)
    return Panel(
        body,
        title=title,
        title_align="left",
        subtitle=Text(persona.name),
        subtitle_align="right",
        border_style=agent_style(persona.slug),
    )


def _draft_table(persona: Persona) -> Table:
    table = Table(title=Text(f"{persona.name} (como está ahora)"), box=box.SIMPLE_HEAD, title_justify="left")
    table.add_column("Rasgo", no_wrap=True)
    table.add_column("Valor")
    data = persona.model_dump(mode="json")
    for name in ALL_PARAMS:
        if name == "argument_style":
            shown = scales.style_phrase(persona.argument_style.value) or ARGUMENT_STYLE_ES[persona.argument_style]
        else:
            shown = scales.describe(name, data[name])
        table.add_row(Text(texts.REVIEW_LABELS[name]), Text(shown))
    for index, line in enumerate(persona.red_lines, start=1):
        table.add_row(Text(f"No acepta {index}"), Text(line))
    if not persona.red_lines:
        table.add_row(Text("Lo que no acepta"), Text("(nada)"))
    return table


def _show_results(ctx: Context, draft: dict[str, Any], answers: list[InterviewAnswer]) -> None:
    check = interview_service.check_draft(draft)
    for number, answer in enumerate(answers, start=1):
        ctx.console.print(_answer_panel(number, answer, check.persona))
    ctx.console.print(_draft_table(check.persona))
    for issue in check.issues:
        ctx.prompter.warn(f"! {issue.message_es}")
    for name in check.defaulted_fields:
        ctx.prompter.warn(f"! {name}: falta el valor; la entrevista usa el valor por defecto.")


def _ask_questions(ctx: Context) -> list[str]:
    questions: list[str] = []
    for number in range(1, MAX_QUESTIONS + 1):
        question = ctx.prompter.ask_line(
            f"Pregunta {number} de {MAX_QUESTIONS} (Enter vacío para terminar)", required=False
        )
        if not question:
            break
        questions.append(question)
    return questions


def _offer_context(ctx: Context, slug: str, situation_slug: str | None) -> InterviewContext | None:
    """The situation context, only when the persona is in the situation and the user accepts."""
    if not situation_slug:
        return None
    try:
        if slug not in situation_service.get(situation_slug).agents:
            return None
    except AppError:
        return None
    if not ctx.prompter.confirm(
        "¿Quieres que conozca el tema y sus secretos?", default=False
    ):
        return None
    try:
        return interview_service.build_context(situation_slug, slug)
    except AppError:
        ctx.prompter.warn("No pude cargar el tema. Las preguntas siguen sin él.")
        return None


def _ask(
    ctx: Context,
    draft: dict[str, Any],
    questions: list[str],
    context: InterviewContext | None,
) -> list[InterviewAnswer] | None:
    """One attempt in a NEW session. ``None`` when the service refused or the model failed."""
    try:
        check = interview_service.check_draft(draft)
        slug = check.persona.slug
        limits = interview_service.limits_for(context)
        with ctx.runtime() as runtime:
            with ctx.progress(names={slug: check.persona.name}, verb="está respondiendo") as progress:
                return interview_service.run_interview(draft, questions, runtime, context, limits, progress)
    except AppError as exc:
        ctx.error(exc)
        return None


def interview_screen(ctx: Context, draft: dict[str, Any], situation_slug: str | None = None) -> dict[str, Any]:
    """Interview a persona draft. Returns the draft, possibly edited. It never saves it."""
    draft = dict(draft)
    ctx.say(BANNER)
    try:
        slug = interview_service.check_draft(draft).persona.slug
    except InvalidInput as exc:
        ctx.error(exc)
        return draft

    try:
        context = _offer_context(ctx, slug, situation_slug)
        questions = _ask_questions(ctx)
        if not questions:
            ctx.say("Sin preguntas: no se hizo la entrevista.")
            return draft
        answers = _ask(ctx, draft, questions, context)
        while True:
            if answers is not None:
                try:
                    _show_results(ctx, draft, answers)
                except AppError as exc:
                    ctx.error(exc)
            choice = ctx.prompter.choose(
                "Preguntas de prueba",
                [
                    ("editar", "e) Cambiar un dato del personaje"),
                    ("repetir", "r) Repetir las mismas preguntas"),
                    ("nuevas", "n) Hacer preguntas nuevas"),
                    ("guardar", "g) Guardar esta conversación de prueba"),
                ],
            )
            if choice == "editar":
                for number, field_name in enumerate(REVIEW_FIELDS, start=1):
                    ctx.say(f"  {number}) {texts.REVIEW_LABELS[field_name]}")
                try:
                    answer = ctx.prompter.ask_line("Escribe el número de lo que quieres cambiar")
                except Cancelled:
                    continue
                name = field_from_answer(answer)
                if name is None:
                    ctx.prompter.warn("No entendí esa opción. Escribe el número de lo que quieres cambiar.")
                    continue
                draft = _edit_one_field(ctx, draft, name, direct=answer.strip() in REVIEW_FIELDS)
                ctx.say("Cambié el dato. Usa r o n para hacer las preguntas otra vez.")
                _show_draft_only(ctx, draft)
            elif choice == "repetir":
                answers = _ask(ctx, draft, questions, context)
            elif choice == "nuevas":
                new_questions = _ask_questions(ctx)
                if not new_questions:
                    ctx.say("Sin preguntas nuevas: se conservan las anteriores.")
                    continue
                questions = new_questions
                answers = _ask(ctx, draft, questions, context)
            elif choice == "guardar":
                if not answers:
                    ctx.prompter.warn("Todavía no hay respuestas que guardar.")
                    continue
                try:
                    interview_service.save_log(draft, answers, context)
                except AppError as exc:
                    ctx.error(exc)
                    continue
                ctx.say("Guardé esta conversación de prueba.")
    except (Cancelled, KeyboardInterrupt):
        ctx.say("Terminaron las preguntas de prueba. Si cambiaste algo del personaje, no se guardó.")
        return draft


def _show_draft_only(ctx: Context, draft: dict[str, Any]) -> None:
    try:
        ctx.console.print(_draft_table(interview_service.check_draft(draft).persona))
    except AppError as exc:
        ctx.error(exc)
