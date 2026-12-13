"""The workspace screen: the fixed 5-step pipeline, step states and ONE suggested next action."""

from __future__ import annotations

from ...errors import AppError
from ...services import situations as situation_service
from ...services.workspace import Action, WorkspaceStatus, workspace_status
from ..input import Cancelled
from ..render import workspace_panel
from .briefing_review import briefing_screen, build_flow, review_flow
from .cast_screen import cast_screen
from .context import Context, guarded
from .debate_screen import start_debate_flow
from .result_screen import result_screen
from .situation_screen import edit_brief, edit_private, manage_agents, situation_screen
from .tools import tools_menu

STEP_KEYS = ("situacion", "cast", "briefing", "debate", "resultado")


def open_step(ctx: Context, slug: str, key: str) -> None:
    if key == "situacion":
        situation_screen(ctx, slug)
    elif key == "cast":
        cast_screen(ctx, slug)
    elif key == "briefing":
        briefing_screen(ctx, slug)
    elif key == "debate":
        start_debate_flow(ctx, slug)
    else:
        result_screen(ctx, slug)


def run_action(ctx: Context, slug: str, status: WorkspaceStatus, action: Action) -> None:
    """Run the suggested next action directly (the same thing the step screen would offer)."""
    key = action.key
    if key == "write_brief":
        edit_brief(ctx, slug)
    elif key == "add_agents":
        manage_agents(ctx, slug)
    elif key == "write_private":
        missing = [a for a in status.situation.agents if not situation_service.get_private(slug, a)]
        edit_private(ctx, slug, missing[0] if missing else status.situation.agents[0])
    elif key == "create_personas":
        cast_screen(ctx, slug)
    elif key in ("build_briefings", "retry_briefings", "build_missing"):
        build_flow(ctx, slug)
    elif key == "rerun":
        build_flow(ctx, slug, new_run=True)
    elif key == "review_briefings":
        review_flow(ctx, slug)
    elif key == "start_debate":
        start_debate_flow(ctx, slug)
    elif key == "view_result":
        result_screen(ctx, slug)
    else:
        open_step(ctx, slug, next((s.key for s in status.steps if s.state != "hecho"), "resultado"))


def workspace_screen(ctx: Context, slug: str) -> None:
    """Show the checklist and loop: Enter runs the suggested action, 1-5 open a step."""
    while True:
        try:
            status = workspace_status(slug)
        except AppError as exc:
            ctx.error(exc)
            return
        ctx.demo_banner()
        ctx.health_banner()
        ctx.console.print(workspace_panel(status))
        ctx.menu("Enter) siguiente paso sugerido · 1-5) abrir un paso · r) re-ejecutar · t) herramientas · b) volver")
        try:
            answer = ctx.prompter.read("> ").strip().lower()
        except Cancelled:
            return  # Ctrl+C / EOF: up one level
        if answer in ("b", "q", "volver"):
            return
        if not answer:
            guarded(ctx, lambda: run_action(ctx, slug, status, status.next_action))  # noqa: B023 (runs immediately inside this loop turn)
        elif answer in ("1", "2", "3", "4", "5"):
            guarded(ctx, lambda: open_step(ctx, slug, STEP_KEYS[int(answer) - 1]))  # noqa: B023 (runs immediately inside this loop turn)
        elif answer == "r":
            guarded(ctx, lambda: build_flow(ctx, slug, new_run=True))
        elif answer == "t":
            guarded(ctx, lambda: tools_menu(ctx))
        else:
            ctx.prompter.warn("Opción no reconocida. Pulsa Enter, 1-5, r, t o b.")
