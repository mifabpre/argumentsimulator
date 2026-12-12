"""Step 5 (Resultado): outcome, votes, weighted tally and the saved debates of a situation."""

from __future__ import annotations

from rich.text import Text

from ...errors import AppError, NotFound
from ...services import debates as debate_service
from ...services._common import resolve_layout
from ...storage.debates import DebateStore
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
from .context import Context, guarded
from .replay_screen import export_markdown, replay_screen


def show_result(ctx: Context, situation: str, ref: str) -> None:
    store = DebateStore(resolve_layout())
    try:
        record = store.load(situation, ref)
    except NotFound as exc:
        ctx.error(exc)
        return
    names = {slug: persona.name for slug, persona in record.personas.items()}
    ctx.say(f"Debate {record.debate_id} · ejecución {record.run_id} · modelo {record.model}" + ("  [MODO DEMO]" if record.demo or record.model == "demo" else ""))
    if record.relations:
        ctx.console.print(relations_table(record.relations, names, title="Relaciones de este debate"))
    if record.votes:
        ctx.console.print(vote_table(record.votes, names))
    for line in outcome_lines(record.outcome):
        ctx.say(line)
    flags = record_red_flags(record)
    if flags:
        ctx.say("Líneas rojas señaladas:")
        styles = name_styles_for(names)
        for line in flags:
            ctx.console.print(Text("  ⚑ ").append_text(styled_log_line(line, styles)))


def result_screen(ctx: Context, slug: str) -> None:
    """Pick a debate of this situation (all runs) and look at its result, replay or export."""
    while True:
        ctx.breadcrumb(slug, "resultado")
        try:
            summaries = [s for s in debate_service.list_debates(slug)]
        except AppError as exc:
            ctx.error(exc)
            return
        if not summaries:
            ctx.say("Esta situación todavía no tiene debates guardados.")
            return
        options = [
            (s.ref, f"{s.ref}  {s.status_es} · {s.outcome}" + ("  (formato antiguo)" if s.legacy else "") + ("  [DEMO]" if s.demo else ""))
            for s in reversed(summaries)
        ]
        try:
            ref = ctx.prompter.choose("Paso 5 · Resultado: elige un debate", options, default=options[0][0])
            summary = next(s for s in summaries if s.ref == ref)
            if not summary.legacy:
                show_result(ctx, slug, ref)
            actions = [("replay", "v) Ver repetición"), ("export", "x) Exportar markdown")]
            if not summary.legacy:
                actions.append(("compare", "c) Comparar con otro debate"))
            action = ctx.prompter.choose("¿Qué haces con este debate?", actions)
        except Cancelled:
            return
        if action == "compare":
            guarded(ctx, lambda: compare_flow(ctx, slug, ref))  # noqa: B023 (runs immediately inside this loop turn)
        elif action == "replay":
            guarded(ctx, lambda: replay_screen(ctx, ref, slug))  # noqa: B023 (runs immediately inside this loop turn)
        else:
            guarded(ctx, lambda: export_markdown(ctx, ref, slug))  # noqa: B023 (runs immediately inside this loop turn)
