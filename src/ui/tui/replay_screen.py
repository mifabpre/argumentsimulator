"""Replay of a saved debate: full text, step by step (Enter = next event) or a document."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from rich.text import Text

from ...config import load_config
from ...engine.replay import describe_event, event_names, render_view
from ...errors import AppError, InvalidInput
from ...services import debates as debate_service
from ...services import situations as situation_service
from ...storage.jsonio import write_text_atomic
from ...storage.paths import slugify
from ..input import Cancelled
from ..render import name_styles_for, relations_table, styled_log_line
from .context import Context
from .files import open_folder


def _step_prompt() -> Text:
    """``Pulsa Enter para ver lo siguiente. Escribe T ... Escribe S ...`` with the keys highlighted."""
    text = Text()
    text.append("Pulsa ", style="hint")
    for word, rest in (
        ("Enter", " para ver lo siguiente. Escribe "),
        ("T", " para ver todo de golpe. Escribe "),
        ("S", " para salir. "),
    ):
        text.append(word, style="key")
        text.append(rest, style="hint")
    return text


_STEP_PROMPT = _step_prompt()


def _document_name(ref: str, situation: str | None) -> str:
    """A readable file name: ``debate-mi-reunion-2026-12-13-1015.md`` (title, local date and time).

    A debate whose record cannot be found (an old file) keeps the name of its file.
    """
    safe_name = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in ref)
    fallback = f"{Path(safe_name).stem}.md"
    summary = next((s for s in debate_service.list_debates(situation) if s.ref == ref), None)
    if summary is None or summary.legacy:
        return fallback
    try:
        title = situation_service.get(summary.situation).title or summary.situation
        moment = datetime.fromisoformat(summary.created_at.replace("Z", "+00:00")).astimezone()
        return f"debate-{slugify(title)}-{moment:%Y-%m-%d-%H%M}.md"
    except (AppError, ValueError):
        return fallback


def _free_name(folder: Path, name: str) -> Path:
    """``name`` in ``folder``, with ``-2``, ``-3``... added before the extension on a collision."""
    target = folder / name
    counter = 2
    while target.exists():
        target = folder / f"{Path(name).stem}-{counter}{Path(name).suffix}"
        counter += 1
    return target


def export_markdown(ctx: Context, ref: str, situation: str | None) -> Path | None:
    """Save the debate as a document under ``<data_root>/exports`` and offer to open the folder."""
    data = debate_service.load_for_replay(ref, situation)
    text = data.text if data.kind == "legacy" else render_view(data.view)  # type: ignore[arg-type]
    folder = load_config().data_root / "exports"
    target = _free_name(folder, _document_name(ref, situation))
    target.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(target, text)
    try:
        open_it = ctx.prompter.confirm(f"Guardado como '{target.name}'. ¿Quieres abrir la carpeta?", default=False)
    except Cancelled:
        return target
    if open_it:
        open_folder(ctx, folder)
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
        ctx.console.print(relations_table(data.relations, data.names, title="Cómo se llevaban en este debate"))
    if not data.events:
        ctx.console.print(render_view(data.view), markup=False, soft_wrap=True)
        return
    try:
        mode = ctx.prompter.choose(
            "¿Cómo quieres ver el debate?",
            [("step", "p) Ver paso a paso"), ("full", "t) Ver todo el texto"), ("export", "x) Guardar como documento")],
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
    pairs: dict[str, tuple[str, str]] = {}
    for event in data.events:
        line = describe_event(event, names, pairs)
        if line is None:
            continue
        ctx.console.print(styled_log_line(line, styles), soft_wrap=True)
        if mode == "step":
            try:
                answer = ctx.prompter.read_styled(_STEP_PROMPT).strip().lower()
            except Cancelled:
                return
            if answer in ("q", "s"):
                return
            if answer == "t":
                mode = "full"
