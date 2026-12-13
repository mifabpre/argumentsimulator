"""Compare two saved debates of one topic, side by side. Read-only: no file, no runtime."""

from __future__ import annotations

from ...errors import AppError
from ...services import debates as debate_service
from ...services import situations as situation_service
from .. import texts
from ..console import agent_styles
from ..input import Cancelled
from ..render import comparison_tables
from .context import Context

SHOW_ALL_LABEL = "t) Mostrar también lo que no cambia"
SHOW_DIFF_LABEL = "t) Mostrar solo lo que cambia"


def _label_of(situation: str, ref: str) -> str:
    """The date label of a debate, never its id."""
    for summary in debate_service.list_debates(situation):
        if summary.ref == ref:
            return texts.debate_choice_label(summary)
    return ""


def compare_screen(ctx: Context, situation: str, ref_a: str, ref_b: str) -> None:
    """Show the differences between two debates; ``t`` toggles the rows that do not change."""
    show_all = False
    while True:
        try:
            comparison = debate_service.compare_debates(situation, ref_a, ref_b)
            labels = (_label_of(situation, ref_a), _label_of(situation, ref_b))
        except AppError as exc:
            ctx.error(exc)
            return
        styles = agent_styles(comparison.names)
        for renderable in comparison_tables(comparison, styles, show_all=show_all, friendly=True, labels=labels):
            ctx.console.print(renderable)
        try:
            ctx.prompter.choose(
                "Comparar dos debates", [("toggle", SHOW_DIFF_LABEL if show_all else SHOW_ALL_LABEL)], allow_back=True
            )
        except Cancelled:
            return
        show_all = not show_all


def _debate_options(summaries: list[debate_service.DebateSummary]) -> list[tuple[str, str]]:
    return [(s.ref, texts.debate_choice_label(s)) for s in reversed(summaries)]


def compare_flow(ctx: Context, situation: str | None = None, first: str | None = None) -> None:
    """Pick the missing pieces (topic, first debate, second debate) and open the comparison.

    From the Resultado step ``situation`` and ``first`` are known; from Herramientas nothing is.
    """
    prompter = ctx.prompter
    try:
        if situation is None:
            situations = situation_service.list_situations()
            if not situations:
                ctx.say("Todavía no tienes temas de debate.")
                return
            situation = prompter.choose(
                "¿De qué tema comparas debates?",
                [(s.slug, s.title or texts.display_name(s.slug)) for s in situations],
            )
        summaries = [s for s in debate_service.list_debates(situation) if not s.legacy]
        if len(summaries) < 2:
            ctx.say("Para comparar necesitas al menos dos debates de este tema.")
            return
        if first is None:
            first = prompter.choose("Elige el primer debate", _debate_options(summaries))
        others = [s for s in summaries if s.ref != first]
        if not others:
            ctx.say("No hay otro debate de este tema para comparar.")
            return
        second = prompter.choose("Elige el segundo debate", _debate_options(others))
    except Cancelled:
        return
    except AppError as exc:
        ctx.error(exc)
        return
    compare_screen(ctx, situation, first, second)
