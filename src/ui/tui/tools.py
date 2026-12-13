"""The tools submenu: everything that is not a step of the pipeline."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from ...config import load_config
from ...platform_support import open_folder_command, system_name
from ...services import cast as cast_service
from ...services import debates as debate_service
from ...services import situations as situation_service
from ...services.workspace import workspace_status
from ...storage.migration import migrate_legacy
from ...storage.paths import DataLayout
from ...storage.settings import SettingsStore
from ..input import Cancelled, resolve_editor
from ..render import persona_table
from .cast_screen import duplicate_flow, edit_flow
from .compare_screen import compare_flow
from .context import Context, guarded
from .replay_screen import replay_screen
from .setup_screen import model_setup, setup_assistant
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


def _editor_label() -> str:
    editor = resolve_editor()
    if editor is None:
        return "Escribir aquí, en esta ventana"
    command = Path(editor.argv[0]).name if editor.argv else ""
    return f"{editor.label_es} ({command})" if command and command != editor.label_es else editor.label_es


def _change_editor(ctx: Context, store: SettingsStore) -> None:
    choice = ctx.prompter.choose(
        "Programa para escribir textos",
        [
            ("system", "El editor del sistema"),
            ("here", "Escribir aquí, en esta ventana"),
            ("other", "Otro programa (escribe su comando)"),
        ],
    )
    settings = store.load()
    if choice == "system":
        settings.editor = None
    elif choice == "here":
        settings.editor = "none"
    else:
        settings.editor = ctx.prompter.ask_line("Comando del programa").strip()
    store.save(settings)
    ctx.say("Guardado.")


def _open_data_folder(ctx: Context, folder: Path) -> None:
    command = open_folder_command(system_name(), folder, shutil.which)
    if command is None:
        ctx.say(f"No pude abrir la carpeta desde aquí. Está en: {folder}")
        return
    try:
        subprocess.run(command, check=False)
    except OSError:
        ctx.say(f"No pude abrir la carpeta desde aquí. Está en: {folder}")


def show_advanced_settings(ctx: Context) -> None:
    config = load_config()
    ctx.say(f"Modelo: {config.model}  (--model, OPENCODE_MODEL o settings.json)")
    ctx.say(f"Editor: {_editor_label()}  (ARGSIM_EDITOR, settings.json, VISUAL o EDITOR)")
    ctx.say(f"Carpeta de datos: {config.data_root}  (--data-root o ARGSIM_HOME)")
    ctx.say(f"Registro: {DataLayout(config.data_root).logs_dir / 'argsim.log'}")


def show_settings(ctx: Context) -> None:
    """The form "Ajustes": model, text editor, data folder, advanced options and the assistant."""
    while True:
        config = load_config()
        store = SettingsStore(DataLayout(config.data_root))
        try:
            choice = ctx.prompter.choose(
                "Ajustes",
                [
                    ("model", f"1) Inteligencia artificial: {config.model} · Cambiar"),
                    ("editor", f"2) Programa para escribir textos: {_editor_label()} · Cambiar"),
                    ("folder", f"3) Dónde se guardan tus cosas: {config.data_root} · Abrir la carpeta"),
                    ("advanced", "4) Opciones avanzadas"),
                    ("assistant", "5) Configurar la inteligencia artificial (asistente)"),
                ],
            )
        except Cancelled:
            return
        if choice == "model":
            guarded(ctx, lambda: model_setup(ctx, store))  # noqa: B023 (runs immediately inside this loop turn)
        elif choice == "editor":
            guarded(ctx, lambda: _change_editor(ctx, store))  # noqa: B023
        elif choice == "folder":
            _open_data_folder(ctx, config.data_root)
        elif choice == "advanced":
            show_advanced_settings(ctx)
        else:
            guarded(ctx, lambda: setup_assistant(ctx, store))  # noqa: B023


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
                    ("asistente", "Configurar la inteligencia artificial (asistente)"),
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
            "asistente": lambda: setup_assistant(ctx, SettingsStore(DataLayout(load_config().data_root))),
        }
        guarded(ctx, actions[choice])
