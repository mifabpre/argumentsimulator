"""The start screen: continue the latest topic, new, copy, demo, tools, help and quit."""

from __future__ import annotations

from ...errors import AppError
from ...services import situations as situation_service
from ...services.workspace import workspace_status
from .. import texts
from ..console import help_text
from ..input import Cancelled, EndOfInput
from ..texts import short_action
from .context import Context, guarded
from .guided import GuidedOption, guided_choice
from .names import agent_names, topic_label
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


def _situation_rows(ctx: Context) -> list[tuple[str, str, str, str]]:
    """One row per topic: ``(slug, title, status, updated_at)``. The status is plain words, never an id."""
    rows: list[tuple[str, str, str, str]] = []
    readable, unreadable = situation_service.list_readable_situations()
    ctx.unreadable_topics = len(unreadable)
    for folder in unreadable:
        ctx.prompter.warn(texts.HUB_UNREADABLE_TOPIC.format(folder=folder))
    for situation in readable:
        title = situation.title or situation.slug
        try:
            status = workspace_status(situation.slug)
            if status.done_count == len(status.steps) and not status.stale_agents and not status.relations_stale:
                summary = "todo listo"
            else:
                summary = f"te falta: {short_action(status.next_action, agent_names(situation.slug))}"
        except AppError:
            summary = "no se pudo leer este tema"
        rows.append((situation.slug, title, summary, situation.updated_at))
    return rows


HUB_ALIASES = {
    "n": "new", "d": "copy", "t": "tools", "h": "help", "p": "demo", "q": "quit", "salir": "quit",
    "m": "tools", "b": "stay", "volver": "stay",
}


def _latest(rows: list[tuple[str, str, str, str]]) -> tuple[str, str, str, str]:
    """The topic with the latest ``updated_at`` (the first one on a tie)."""
    return max(rows, key=lambda row: row[3])


def show_start(ctx: Context) -> None:
    ctx.demo_banner()
    ctx.health_banner(hub=True)


def pick_topic(ctx: Context, rows: list[tuple[str, str, str, str]]) -> str | None:
    """Choice 2: the numbered list of topics with their status. Returns the slug (None: nothing to open)."""
    if not rows:
        ctx.say(texts.HUB_NO_TOPICS)
        return None
    options = [(slug, topic_label(title, summary)) for slug, title, summary, _ in rows]
    return ctx.prompter.choose(texts.HUB_PICK_TOPIC, options, help_text=texts.HELP_BY_SCREEN["hub"])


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
    """The start screen loop. Ctrl+C asks whether to quit; EOF quits; ``b`` does nothing."""
    while True:
        try:
            rows = _situation_rows(ctx)
        except AppError as exc:
            ctx.error(exc)
            rows = []
        show_start(ctx)
        if rows:
            latest = _latest(rows)
            next_label = texts.HUB_CONTINUE_HINT.format(title=latest[1])
            next_hint = ""
        else:
            latest = None
            next_label = texts.HUB_UNREADABLE_ONLY if getattr(ctx, "unreadable_topics", 0) else texts.HUB_EMPTY
            next_hint = ""
        main = [
            GuidedOption("new", texts.HUB_NEW),
            GuidedOption("open", texts.HUB_CONTINUE),
            GuidedOption("copy", texts.HUB_COPY),
            GuidedOption("demo", texts.HUB_DEMO),
            GuidedOption("tools", texts.MORE_OPTIONS),
            GuidedOption("help", texts.HUB_HELP),
            GuidedOption("quit", texts.HUB_QUIT),
        ]
        # A topic whose name equals a command (n, q, h, ayuda...) is reachable by number from item 2.
        reserved = {*HUB_ALIASES, "?", "ayuda"}
        aliases = {
            slug: f"slug:{slug}" for slug, _, _, _ in rows if slug not in reserved and not slug.isdigit()
        }
        aliases.update(HUB_ALIASES)
        try:
            choice = guided_choice(
                ctx, "hub", main, (), aliases, next_label=next_label, next_key="enter", next_hint=next_hint,
                title=texts.HUB_QUESTION, back=False, help_extra=texts.HUB_HELP_MORE, completions=[slug for slug, _, _, _ in rows],
            )
        except EndOfInput:
            return 0
        except Cancelled:
            try:
                if ctx.prompter.confirm(texts.QUIT_QUESTION, default=True):
                    return 0
            except Cancelled:
                return 0
            continue
        ctx.redirect = ""
        if choice == "quit":
            return 0
        if choice == "stay":
            continue
        if choice == "enter":
            choice = f"slug:{latest[0]}" if latest else "new"
        if choice == "help":
            ctx.console.print(help_text(HELP))
        elif choice == "demo":
            start_demo(ctx)
        elif choice == "tools":
            guarded(ctx, lambda: tools_menu(ctx))
        elif choice == "new":
            slug = guarded(ctx, lambda: start_new_situation(ctx))
            if slug:
                workspace_screen(ctx, slug)
        elif choice == "copy":
            slug = guarded(ctx, lambda: duplicate_situation(ctx))
            if slug:
                workspace_screen(ctx, slug)
        elif choice == "open":
            slug = guarded(ctx, lambda: pick_topic(ctx, rows))  # noqa: B023 (runs immediately inside this loop turn)
            if slug:
                workspace_screen(ctx, slug)
        elif choice.startswith("slug:"):
            workspace_screen(ctx, choice[5:])
