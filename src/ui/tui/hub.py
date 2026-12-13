"""The start screen: situations with a one-line status, new situation, tools, help, quit."""

from __future__ import annotations

from rich import box
from rich.markup import escape
from rich.table import Table

from ...errors import AppError
from ...services import situations as situation_service
from ...services.workspace import workspace_status
from ..input import Cancelled, EndOfInput
from ..texts import HUB_EMPTY, HUB_TITLE, short_action
from .context import Context, guarded
from .names import agent_names
from .situation_screen import duplicate_situation, start_new_situation
from .tools import tools_menu
from .workspace import workspace_screen

HELP = """Cómo funciona
  Cada tema de debate sigue 5 pasos:
    1. Tema          escribe la descripción y lo que solo sabe cada personaje
    2. Personajes    crea o elige a quienes participan
    3. Preparación   cada personaje se forma una idea del tema; tú la miras
    4. Debate        los personajes hablan de dos en dos, en privado; tú diriges
    5. Resultado     la votación, volver a ver el debate y guardarlo como documento
  Al abrir un tema verás qué está hecho, qué falta y qué hacer ahora.
  Escribe b para volver en cualquier menú. Lo que ya guardaste nunca se pierde."""


def _situation_rows(ctx: Context) -> list[tuple[str, str, str]]:
    """One row per topic: ``(slug, title, status)``. The status is plain words, never an id."""
    rows: list[tuple[str, str, str]] = []
    for situation in situation_service.list_situations():
        title = situation.title or situation.slug
        try:
            status = workspace_status(situation.slug)
            if status.done_count == len(status.steps) and not status.stale_agents and not status.relations_stale:
                summary = "todo listo"
            else:
                summary = f"te falta: {short_action(status.next_action, agent_names(situation.slug))}"
        except AppError:
            summary = "no se pudo leer este tema"
        rows.append((situation.slug, title, summary))
    return rows


def show_start(ctx: Context, rows: list[tuple[str, str, str]]) -> None:
    ctx.demo_banner()
    ctx.health_banner(hub=True)
    table = Table(title=HUB_TITLE, box=box.SIMPLE_HEAD, title_justify="left")
    table.add_column("Nº", justify="right")
    table.add_column("Tema de debate")
    for index, (_slug, title, summary) in enumerate(rows, start=1):
        table.add_row(str(index), escape(f"{title} · {summary}"))
    ctx.console.print(table if rows else HUB_EMPTY)
    ctx.menu(
        "Escribe el número de un tema para abrirlo · n) empezar un tema nuevo · d) copiar un tema · "
        "t) herramientas · p) probar sin inteligencia artificial · h) ayuda · q) salir"
    )


def start_demo(ctx: Context) -> None:
    """Switch this session to the demo: every model call is simulated and records get the model ``demo``."""
    from ...config import enable_demo
    from ...llm.fake import demo_runtime

    enable_demo()
    ctx.demo = True
    ctx.runtime_factory = demo_runtime
    ctx.debate_runtime_factory = None
    if ctx.health is not None:
        ctx.health.mark_demo()


def run_tui(ctx: Context) -> int:
    """The start screen loop. Ctrl+C asks whether to quit; EOF quits."""
    while True:
        try:
            rows = _situation_rows(ctx)
        except AppError as exc:
            ctx.error(exc)
            rows = []
        show_start(ctx, rows)
        try:
            answer = ctx.prompter.read("> ", [slug for slug, _, _ in rows]).strip()
        except EndOfInput:
            return 0
        except Cancelled:
            try:
                if ctx.prompter.confirm("¿Quieres salir del programa?", default=True):
                    return 0
            except Cancelled:
                return 0
            continue
        lowered = answer.lower()
        ctx.redirect = ""
        if lowered in ("q", "salir"):
            return 0
        if lowered in ("h", "ayuda"):
            ctx.say(HELP)
        elif lowered == "p":
            start_demo(ctx)
        elif lowered == "t":
            guarded(ctx, lambda: tools_menu(ctx))
        elif lowered == "n":
            slug = guarded(ctx, lambda: start_new_situation(ctx))
            if slug:
                workspace_screen(ctx, slug)
        elif lowered == "d":
            slug = guarded(ctx, lambda: duplicate_situation(ctx))
            if slug:
                workspace_screen(ctx, slug)
        elif answer.isdigit() and 1 <= int(answer) <= len(rows):
            workspace_screen(ctx, rows[int(answer) - 1][0])
        elif any(slug == answer for slug, _, _ in rows):
            workspace_screen(ctx, answer)
        elif answer:
            ctx.prompter.warn("No entendí esa opción. Escribe el número de un tema, o n, d, t, p, h, q.")
