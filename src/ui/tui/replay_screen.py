"""Replay of a saved debate: full text, step by step (Enter = next event) or markdown export."""

from __future__ import annotations

from pathlib import Path

from ...config import load_config
from ...engine.replay import describe_event, event_names, render_view
from ...errors import AppError, InvalidInput
from ...services import debates as debate_service
from ...storage.jsonio import write_text_atomic
from ..input import Cancelled
from ..render import name_styles_for, relations_table, styled_log_line
from .context import Context


def export_markdown(ctx: Context, ref: str, situation: str | None) -> Path | None:
    """Write the debate as markdown under ``<data_root>/exports``; asks before overwriting."""
    data = debate_service.load_for_replay(ref, situation)
    text = data.text if data.kind == "legacy" else render_view(data.view)  # type: ignore[arg-type]
    safe_name = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in ref)
    target = load_config().data_root / "exports" / f"{Path(safe_name).stem}.md"
    if target.exists() and not ctx.prompter.confirm(f"El archivo {target.name} ya existe. ¿Sobrescribirlo?"):
        ctx.say("No se exportó nada.")
        return None
    target.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(target, text)
    ctx.say(f"Exportado a {target}")
    return target


def replay_screen(ctx: Context, ref: str, situation: str | None = None) -> None:
    """Replay one debate. Never starts a runtime."""
    try:
        data = debate_service.load_for_replay(ref, situation)
    except AppError as exc:
        ctx.error(exc)
        return
    if data.kind == "legacy":
        ctx.console.print(data.text, markup=False, soft_wrap=True)
        return
    assert data.view is not None
    if data.relations:
        ctx.console.print(relations_table(data.relations, data.names, title="Relaciones de este debate"))
    if not data.events:
        ctx.console.print(render_view(data.view), markup=False, soft_wrap=True)
        return
    try:
        mode = ctx.prompter.choose(
            "¿Cómo quieres ver la repetición?",
            [("step", "p) Paso a paso (Enter = siguiente evento)"), ("full", "t) Todo el texto"), ("export", "x) Exportar a markdown")],
        )
    except Cancelled:
        return
    if mode == "export":
        try:
            export_markdown(ctx, ref, situation)
        except (AppError, InvalidInput) as exc:
            ctx.error(exc)
        return
    names = event_names(data.events)
    styles = name_styles_for(names)
    for event in data.events:
        line = describe_event(event, names)
        if line is None:
            continue
        ctx.console.print(styled_log_line(line, styles), soft_wrap=True)
        if mode == "step":
            try:
                answer = ctx.prompter.read("[Enter = siguiente, t = el resto, q = salir] ").strip().lower()
            except Cancelled:
                return
            if answer == "q":
                return
            if answer == "t":
                mode = "full"
