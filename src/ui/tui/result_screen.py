"""Step 5 (Resultado): what the debate decided, who voted what, and the saved debates of a topic."""

from __future__ import annotations

from rich.text import Text

from ...config import load_config
from ...errors import AppError, NotFound
from ...services import debates as debate_service
from ...services._common import resolve_layout
from ...storage.debates import DebateStore
from ...storage.paths import DataLayout
from .. import texts
from ..input import Cancelled
from ..render import (
    name_styles_for,
    outcome_lines,
    record_red_flags,
    relations_table,
    styled_log_line,
    vote_table,
)
from .compare_screen import compare_flow
from .context import Context, guarded, went_back
from .replay_screen import export_markdown, replay_screen


def show_result(ctx: Context, situation: str, ref: str) -> None:
    store = DebateStore(resolve_layout())
    try:
        record = store.load(situation, ref)
    except NotFound as exc:
        ctx.error(exc)
        return
    names = {slug: persona.name for slug, persona in record.personas.items()}
    demo = record.demo or record.model == "demo"
    when = texts.spanish_datetime(record.created_at) or "fecha desconocida"
    ctx.console.print(Text(f"Debate del {when}" + (f" {texts.HIDDEN_DEMO_TAG}" if demo else ""), style="title"))
    if record.relations:
        ctx.console.print(relations_table(record.relations, names, title="Cómo se llevaban en este debate"))
    if record.votes:
        ctx.console.print(vote_table(record.votes, names))
    ctx.console.print(Text(texts.outcome_sentence(record.outcome, len(record.personas)), style="emphasis"))
    flags = record_red_flags(record, plain=True)
    if flags:
        ctx.console.print(Text("Dijeron algo que no aceptan:", style="warn"))
        styles = name_styles_for(names)
        for line in flags:
            ctx.console.print(Text("  ⚑ ").append_text(styled_log_line(line, styles)))


def show_details(ctx: Context, situation: str, ref: str) -> None:
    """"Ver más detalles": the weighted tally, the attempt, the model and the number of the debate."""
    store = DebateStore(resolve_layout())
    try:
        record = store.load(situation, ref)
    except NotFound as exc:
        ctx.error(exc)
        return
    lines = outcome_lines(record.outcome)
    ctx.console.print(Text(lines[0], style="emphasis"))
    for line in lines[1:]:
        ctx.say(line)
    for label, value in (
        ("Intento", record.run_id),
        ("Inteligencia artificial", record.model),
        ("Número del debate", record.debate_id),
        ("Semilla (solo informativo)", record.config.seed),
        ("Registro", DataLayout(load_config().data_root).logs_dir / "argsim.log"),
    ):
        ctx.console.print(Text().append(f"{label}: ", style="hint").append(str(value)))


def result_screen(ctx: Context, slug: str) -> None:
    """Pick a debate of this topic (all attempts) and look at its result, replay or document."""
    while True:
        ctx.breadcrumb(slug, "resultado")
        try:
            summaries = [s for s in debate_service.list_debates(slug)]
        except AppError as exc:
            ctx.error(exc)
            return
        if not summaries:
            ctx.say("Este tema todavía no tiene debates guardados.")
            return
        options = [(s.ref, texts.debate_choice_label(s)) for s in reversed(summaries)]
        try:
            ref = ctx.prompter.choose("Paso 5 · Resultado. ¿Qué debate quieres ver?", options, default=options[0][0], help_text=texts.HELP_BY_SCREEN["resultado"])
            summary = next(s for s in summaries if s.ref == ref)
            if not summary.legacy:
                show_result(ctx, slug, ref)
            actions = [("replay", "v) Volver a ver el debate"), ("export", "x) Guardar el debate como documento")]
            if not summary.legacy:
                actions.append(("compare", "c) Comparar con otro debate"))
                actions.append(("details", "d) Ver más detalles"))
            action = ctx.prompter.choose(
                "¿Qué quieres hacer con este debate?", actions, help_text=texts.HELP_BY_SCREEN["resultado"]
            )
            while action == "details":
                show_details(ctx, slug, ref)
                action = ctx.prompter.choose(
                    "¿Qué quieres hacer con este debate?", actions, help_text=texts.HELP_BY_SCREEN["resultado"]
                )
        except Cancelled as exc:
            went_back(ctx, exc)
            return
        if action == "compare":
            guarded(ctx, lambda: compare_flow(ctx, slug, ref))  # noqa: B023 (runs immediately inside this loop turn)
        elif action == "replay":
            guarded(ctx, lambda: replay_screen(ctx, ref, slug))  # noqa: B023 (runs immediately inside this loop turn)
        else:
            guarded(ctx, lambda: export_markdown(ctx, ref, slug))  # noqa: B023 (runs immediately inside this loop turn)
