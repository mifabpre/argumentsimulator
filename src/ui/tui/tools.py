"""The tools submenu: everything that is not a step of the pipeline."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from ...config import load_config
from ...services import cast as cast_service
from ...services import debates as debate_service
from ...services import situations as situation_service
from ...services.workspace import workspace_status
from ...storage.migration import migrate_legacy
from ...storage.paths import DataLayout
from ...storage.settings import SettingsStore
from .. import texts
from ..input import Cancelled, resolve_editor
from ..render import persona_table
from .cast_screen import duplicate_flow, edit_flow
from .compare_screen import compare_flow
from .context import Context, guarded, went_back
from .files import open_folder
from .guided import GuidedOption, guided_choice
from .names import agent_names, plain_warnings, topic_label
from .replay_screen import replay_screen
from .setup_screen import model_setup, setup_assistant
from .situation_screen import duplicate_situation, list_templates


def _topic_titles() -> dict[str, str]:
    """Slug to the title the user typed, for every topic that can be read."""
    titles: dict[str, str] = {}
    for situation in situation_service.list_situations():
        titles[situation.slug] = situation.title or texts.display_name(situation.slug)
    return titles


def list_personas(ctx: Context) -> None:
    listings, warnings = cast_service.list_personas()
    for warning in plain_warnings(warnings):
        ctx.prompter.warn(warning)
    if not listings:
        ctx.say("Todavía no tienes personajes.")
        return
    titles = _topic_titles()
    rows = []
    for item in listings:
        tags = [] if item.reviewed else ["falta mirarlo"]
        if item.used_by:
            tags.append("en: " + ", ".join(titles.get(slug, texts.display_name(slug)) for slug in item.used_by))
        rows.append((item.persona.slug, item.persona.name, item.persona.archetype, " · ".join(tags)))
    ctx.console.print(persona_table(rows))


def list_situations(ctx: Context) -> None:
    situations = situation_service.list_situations()
    if not situations:
        ctx.say("Todavía no tienes temas de debate.")
        return
    for situation in situations:
        title = situation.title or texts.display_name(situation.slug)
        try:
            status = workspace_status(situation.slug)
            if status.done_count == len(status.steps):
                ctx.console.print(topic_label(title, "todo listo", "  "))
            else:
                names = agent_names(situation.slug)
                ctx.console.print(topic_label(title, f"te falta: {texts.short_action(status.next_action, names)}", "  "))
        except Exception:  # a damaged topic must not break the list
            ctx.console.print(topic_label(title, "no se pudo leer este tema", "  "))


def list_debates(ctx: Context) -> list:
    summaries = debate_service.list_debates()
    if not summaries:
        ctx.say("Todavía no hay debates guardados.")
    titles = _topic_titles()
    for item in summaries:
        topic = titles.get(item.situation, texts.display_name(item.situation))
        ctx.say("  " + texts.debate_choice_label(item, topic))
    return summaries


def replay_any(ctx: Context) -> None:
    summaries = debate_service.list_debates()
    if not summaries:
        ctx.say("Todavía no hay debates guardados.")
        return
    titles = _topic_titles()
    options = [
        (s.ref, texts.debate_choice_label(s, titles.get(s.situation, texts.display_name(s.situation))))
        for s in reversed(summaries)
    ]
    ref = ctx.prompter.choose("¿Qué debate quieres volver a ver?", options)
    summary = next(s for s in summaries if s.ref == ref)
    replay_screen(ctx, ref, None if summary.legacy else summary.situation)


def run_migration(ctx: Context) -> None:
    layout = DataLayout(load_config().data_root)
    plan = migrate_legacy(layout, dry_run=True)
    if not plan.migrated:
        ctx.say("No hay temas guardados con una versión anterior.")
        return
    titles = _topic_titles()
    for item in plan.migrated:
        name = titles.get(item.slug, texts.display_name(item.slug))
        ctx.say(f"El tema '{name}' se guardó con una versión anterior. Se arregla sin borrar nada.")
    if ctx.prompter.confirm("¿Arreglarlos ahora?"):
        report = migrate_legacy(layout, dry_run=False)
        ctx.say(f"Arreglé {len(report.migrated)} tema(s).")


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
                help_text=texts.HELP_BY_SCREEN["settings"],
            )
        except Cancelled as exc:
            went_back(ctx, exc)
            return
        if choice == "model":
            guarded(ctx, lambda: model_setup(ctx, store))  # noqa: B023 (runs immediately inside this loop turn)
        elif choice == "editor":
            guarded(ctx, lambda: _change_editor(ctx, store))  # noqa: B023
        elif choice == "folder":
            open_folder(ctx, config.data_root)
        elif choice == "advanced":
            show_advanced_settings(ctx)
        else:
            guarded(ctx, lambda: setup_assistant(ctx, store))  # noqa: B023


def tools_menu(ctx: Context) -> None:
    ctx.redirect = ""
    try:
        _tools_loop(ctx)
    finally:
        ctx.redirect = ""


TOOL_GROUPS: dict[str, list[tuple[str, str]]] = {
    "personas": [
        ("personajes", "Ver mis personajes"),
        ("editar", "Cambiar un personaje"),
        ("duplicarp", "Hacer una copia de un personaje"),
    ],
    "temas": [
        ("situaciones", "Ver todos mis temas de debate"),
        ("duplicars", "Hacer una copia de un tema"),
        ("debates", "Ver todos los debates (también los guardados con una versión anterior)"),
        ("repetir", "Volver a ver un debate guardado"),
        ("comparar", "Comparar dos debates"),
        ("plantillas", "Ver los modelos de tema"),
    ],
    "ajustes": [
        ("ajustes", "Ajustes (inteligencia artificial, editor, carpeta de datos)"),
        ("asistente", "Configurar la inteligencia artificial (asistente)"),
        ("migrar", "Arreglar temas guardados con una versión anterior"),
    ],
}
GROUP_TITLES = {
    "personas": texts.TOOLS_GROUP_PERSONAS,
    "temas": texts.TOOLS_GROUP_TOPICS,
    "ajustes": texts.TOOLS_GROUP_SETTINGS,
}


def tool_actions(ctx: Context) -> dict[str, Callable[[], object]]:
    """Every tool action by key. The 12 actions of the old flat menu all live here."""
    return {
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


def _tools_loop(ctx: Context) -> None:
    actions = tool_actions(ctx)
    # The old keys of the flat menu still work as hidden shortcuts and go straight to the action.
    aliases = {key: f"do:{key}" for key in actions}
    while True:
        try:
            choice = guided_choice(
                ctx,
                "tools",
                [GuidedOption(group, GROUP_TITLES[group]) for group in TOOL_GROUPS],
                (),
                aliases,
                title=texts.TOOLS_TITLE,
            )
        except Cancelled as exc:
            went_back(ctx, exc)
            return
        if choice.startswith("do:"):
            key = choice[3:]
        else:
            try:
                key = ctx.prompter.choose(GROUP_TITLES[choice], TOOL_GROUPS[choice], help_text=texts.HELP_BY_SCREEN["tools"])
            except Cancelled as exc:
                went_back(ctx, exc)  # up from the group to the three groups
                continue
        guarded(ctx, actions[key])
