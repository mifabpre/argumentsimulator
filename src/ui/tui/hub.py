"""The start screen: situations with a one-line status, new situation, tools, help, quit."""

from __future__ import annotations

from rich import box
from rich.markup import escape
from rich.table import Table

from ...errors import AppError
from ...services import situations as situation_service
from ...services.workspace import workspace_status
from ..input import Cancelled, EndOfInput
from .context import Context, guarded
from .situation_screen import duplicate_situation, start_new_situation
from .tools import tools_menu
from .workspace import workspace_screen

HELP = """Cómo funciona
  Cada situación sigue 5 pasos fijos:
    1. Situación  escribe el brief y el conocimiento privado de cada agente
    2. Elenco     genera o elige los personajes (con sus 5 parámetros)
    3. Briefing   cada agente forma su opinión; tú la revisas
    4. Debate     discusiones privadas por parejas; tú eres el moderador
    5. Resultado  votación, repetición y exportación
  En el espacio de trabajo de una situación verás qué está hecho, qué falta y qué hacer ahora.
  Ctrl+C sube un nivel y nunca pierde lo ya guardado. Escribe 'b' para volver en cualquier menú."""


def _situation_rows(ctx: Context) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    for situation in situation_service.list_situations():
        try:
            status = workspace_status(situation.slug)
            summary = f"{status.done_count}/{len(status.steps)} pasos · siguiente: {status.next_action.label_es}"
        except AppError as exc:
            summary = f"no se pudo leer: {exc.message_es}"
        rows.append((situation.slug, situation.title or situation.slug, summary))
    return rows


def show_start(ctx: Context, rows: list[tuple[str, str, str]]) -> None:
    ctx.demo_banner()
    ctx.health_banner(hub=True)
    table = Table(title="Situaciones", box=box.SIMPLE_HEAD, title_justify="left")
    table.add_column("#", justify="right")
    table.add_column("Situación")
    table.add_column("Estado")
    for index, (_slug, title, summary) in enumerate(rows, start=1):
        table.add_row(str(index), escape(title), escape(summary))
    ctx.console.print(table if rows else "Todavía no hay situaciones. Crea una con 'n'.")
    ctx.menu("Número) abrir · n) nueva situación · d) duplicar una situación · t) herramientas · p) Probar sin inteligencia artificial · h) ayuda · q) salir")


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
                if ctx.prompter.confirm("¿Salir de la aplicación?", default=True):
                    return 0
            except Cancelled:
                return 0
            continue
        lowered = answer.lower()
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
            ctx.prompter.warn("Opción no reconocida. Escribe el número de una situación, n, d, t, p, h o q.")
