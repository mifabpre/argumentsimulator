"""The tools submenu: everything that is not a step of the pipeline."""

from __future__ import annotations

from pathlib import Path

from ...config import load_config
from ...services import cast as cast_service
from ...services import debates as debate_service
from ...services import situations as situation_service
from ...services.workspace import workspace_status
from ...storage.migration import migrate_legacy
from ...storage.paths import DataLayout
from ..input import Cancelled, resolve_editor
from ..render import persona_table
from .cast_screen import duplicate_flow, edit_flow
from .compare_screen import compare_flow
from .context import Context, guarded
from .replay_screen import replay_screen
from .situation_screen import duplicate_situation, list_templates


def list_personas(ctx: Context) -> None:
    listings, warnings = cast_service.list_personas()
    for warning in warnings:
        ctx.prompter.warn(warning)
    if not listings:
        ctx.say("El elenco está vacío.")
        return
    rows = [
        (
            item.persona.slug, item.persona.name, item.persona.archetype,
            ("" if item.reviewed else "sin revisar") + (f" · usado en {', '.join(item.used_by)}" if item.used_by else ""),
        )
        for item in listings
    ]
    ctx.console.print(persona_table(rows))


def list_situations(ctx: Context) -> None:
    situations = situation_service.list_situations()
    if not situations:
        ctx.say("No hay situaciones.")
        return
    for situation in situations:
        try:
            done = workspace_status(situation.slug).done_count
            ctx.say(f"  {situation.slug}  {situation.title}  ({done}/5 pasos)")
        except Exception:  # a damaged situation must not break the list
            ctx.say(f"  {situation.slug}  {situation.title}  (no se pudo leer)")


def list_debates(ctx: Context) -> list:
    summaries = debate_service.list_debates()
    if not summaries:
        ctx.say("No hay debates guardados.")
    for item in summaries:
        tag = "  (formato antiguo)" if item.legacy else ""
        ctx.say(f"  {item.ref}  [{item.situation}]  {item.status_es} · {item.outcome}{tag}")
    return summaries


def replay_any(ctx: Context) -> None:
    summaries = debate_service.list_debates()
    if not summaries:
        ctx.say("No hay debates guardados.")
        return
    options = [(s.ref, f"{s.ref}  [{s.situation}] {s.status_es} · {s.outcome}") for s in reversed(summaries)]
    ref = ctx.prompter.choose("¿Qué debate repites?", options)
    summary = next(s for s in summaries if s.ref == ref)
    replay_screen(ctx, ref, None if summary.legacy else summary.situation)


def run_migration(ctx: Context) -> None:
    layout = DataLayout(load_config().data_root)
    plan = migrate_legacy(layout, dry_run=True)
    if not plan.migrated:
        ctx.say("No hay situaciones antiguas que migrar.")
        return
    for item in plan.migrated:
        ctx.say(f"Situación '{item.slug}': se añadirían {len(item.files)} archivo(s) nuevo(s); los antiguos no se tocan.")
    if ctx.prompter.confirm("¿Migrar ahora?"):
        report = migrate_legacy(layout, dry_run=False)
        ctx.say(f"{len(report.migrated)} situación(es) migrada(s).")


def show_settings(ctx: Context) -> None:
    config = load_config()
    ctx.say(f"Modelo: {config.model}  (cambia con --model u OPENCODE_MODEL)")
    editor = resolve_editor()
    if editor is None:
        shown = "ninguno (se usa el bloque terminado en .fin)"
    else:
        command = Path(editor.argv[0]).name if editor.argv else ""
        shown = f"{editor.label_es} ({command})" if command and command != editor.label_es else editor.label_es
    ctx.say(f"Editor: {shown}  (ARGSIM_EDITOR, settings.json, VISUAL o EDITOR)")
    ctx.say(f"Carpeta de datos: {config.data_root}  (--data-root o ARGSIM_HOME)")
    ctx.say(f"Registro: {config.data_root / 'logs' / 'argsim.log'}")


def tools_menu(ctx: Context) -> None:
    while True:
        try:
            choice = ctx.prompter.choose(
                "Herramientas",
                [
                    ("personajes", "Ver los personajes del elenco"),
                    ("editar", "Editar un personaje"),
                    ("duplicarp", "Duplicar un personaje"),
                    ("situaciones", "Ver todas las situaciones"),
                    ("duplicars", "Duplicar una situación"),
                    ("debates", "Ver todos los debates (incluidos los antiguos)"),
                    ("repetir", "Repetir un debate guardado"),
                    ("comparar", "Comparar dos debates"),
                    ("plantillas", "Ver plantillas de situación"),
                    ("migrar", "Migrar situaciones antiguas"),
                    ("ajustes", "Ajustes (modelo, editor, carpeta de datos)"),
                ],
            )
        except Cancelled:
            return
        actions = {
            "personajes": lambda: list_personas(ctx),
            "editar": lambda: edit_flow(ctx, None),
            "duplicarp": lambda: duplicate_flow(ctx, None),
            "situaciones": lambda: list_situations(ctx),
            "duplicars": lambda: duplicate_situation(ctx),
            "plantillas": lambda: list_templates(ctx),
            "debates": lambda: list_debates(ctx),
            "repetir": lambda: replay_any(ctx),
            "comparar": lambda: compare_flow(ctx),
            "migrar": lambda: run_migration(ctx),
            "ajustes": lambda: show_settings(ctx),
        }
        guarded(ctx, actions[choice])
