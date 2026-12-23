"""The workspace screen: the fixed 5-step pipeline, step states and ONE suggested next action."""

from __future__ import annotations

from ...errors import AppError
from ...services import situations as situation_service
from ...services.workspace import Action, WorkspaceStatus, workspace_status
from .. import texts
from ..friendly import ACTION_CAST, ACTION_PREPARATION, ACTION_RERUN
from ..input import Cancelled
from ..render import workspace_panel
from .briefing_review import briefing_screen, build_flow, review_flow
from .cast_screen import cast_screen
from .context import Context, guarded, went_back
from .debate_screen import start_debate_flow
from .guided import GuidedOption, guided_choice
from .names import agent_names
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


def _follow_redirect(ctx: Context, slug: str) -> None:
    """After an error that said where to go ("Pulsa Enter para crearlo ahora"), go there once."""
    action, ctx.redirect = ctx.redirect, ""
    if action == ACTION_CAST:
        guarded(ctx, lambda: open_step(ctx, slug, "cast"))
    elif action == ACTION_PREPARATION:
        guarded(ctx, lambda: open_step(ctx, slug, "briefing"))
    elif action == ACTION_RERUN:
        guarded(ctx, lambda: build_flow(ctx, slug, new_run=True))


def workspace_screen(ctx: Context, slug: str) -> None:
    """Show the checklist and the next step large. Enter runs it; ``m`` shows the other options."""
    ctx.redirect = ""
    while True:
        try:
            status = workspace_status(slug)
        except AppError as exc:
            ctx.error(exc)
            return
        ctx.demo_banner()
        ctx.health_banner()
        try:
            names = agent_names(slug)
        except AppError:
            names = {}
        ctx.console.print(workspace_panel(status, names))
        more = [
            GuidedOption("steps", texts.WORKSPACE_STEP_OPTION),
            GuidedOption("rerun", texts.WORKSPACE_RERUN_OPTION),
            GuidedOption("tools", texts.WORKSPACE_TOOLS_OPTION),
        ]
        aliases = {str(number): f"step:{key}" for number, key in enumerate(STEP_KEYS, start=1)}
        aliases["q"] = "back"
        try:
            choice = guided_choice(
                ctx, "workspace", [], more, aliases, next_label=texts.action_label(status.next_action, names),
                footer_enter=texts.WORKSPACE_ENTER_FOOTER,
            )
        except Cancelled as exc:
            went_back(ctx, exc)
            return  # Ctrl+C / EOF / b: up one level
        ctx.redirect = ""  # only an error raised by THIS action may redirect
        if choice == "back":
            return
        if choice == "next":
            guarded(ctx, lambda: run_action(ctx, slug, status, status.next_action))  # noqa: B023 (runs immediately inside this loop turn)
        elif choice.startswith("step:"):
            guarded(ctx, lambda: open_step(ctx, slug, choice[5:]))  # noqa: B023 (runs immediately inside this loop turn)
        elif choice == "rerun":
            guarded(ctx, lambda: build_flow(ctx, slug, new_run=True))
        elif choice == "tools":
            guarded(ctx, lambda: tools_menu(ctx))
        if choice == "tools":
            ctx.redirect = ""  # an error inside the tools never sends the user to a step
        _follow_redirect(ctx, slug)
