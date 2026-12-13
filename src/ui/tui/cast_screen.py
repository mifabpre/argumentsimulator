"""Step 2 (Elenco): one screen to generate, create from a description, edit and review personas."""

from __future__ import annotations

from typing import Any

from rich import box
from rich.markup import escape
from rich.table import Table

from ...domain.persona import ALL_PARAMS, PARAM_LABELS_ES, check_persona
from ...errors import AppError, Conflict, InvalidInput, NotFound
from ...services import cast as cast_service
from ...services import situations as situation_service
from ...services._common import resolve_layout
from ...storage.paths import validate_slug
from ...storage.personas import PersonaStore
from ..input import Cancelled
from .context import Context, guarded
from .situation_screen import pick_personas

REVIEW_FIELDS: tuple[str, ...] = (
    "name", "archetype", "description", "values", "speaking_style", "red_lines", "background", *ALL_PARAMS,
)
FIELD_LABELS: dict[str, str] = {
    "name": "nombre",
    "archetype": "arquetipo",
    "description": "descripción",
    "values": "valores (separa con ;)",
    "speaking_style": "estilo al hablar",
    "red_lines": "líneas rojas (separa con ;)",
    "background": "antecedentes",
    **PARAM_LABELS_ES,
}
LONG_TEXT_FIELDS = ("description", "background")


def _display(value: Any) -> str:
    if isinstance(value, list):
        return "; ".join(str(v) for v in value)
    return "" if value is None else str(value)


def review_table(draft: dict[str, Any], check: Any) -> Table:
    table = Table(title=f"Personaje '{draft.get('slug', '')}'", box=box.SIMPLE_HEAD, title_justify="left")
    table.add_column("Campo", no_wrap=True)
    table.add_column("Qué es")
    table.add_column("Valor")
    persona_data = check.persona.model_dump(mode="json")
    for name in REVIEW_FIELDS:
        value = _display(draft.get(name, persona_data.get(name)))
        bad = any(issue.field == name for issue in check.issues)
        note = "  (por defecto: confírmalo o cámbialo)" if name in check.defaulted_fields else ""
        style = "yellow" if bad or note else None
        table.add_row(name, FIELD_LABELS[name], f"{escape(value)}{note}", style=style)
    return table


def _edit_one_field(ctx: Context, draft: dict[str, Any], name: str) -> dict[str, Any]:
    """Ask for a new value of one field. Returns the (possibly changed) draft; never saves."""
    slug = str(draft.get("slug", ""))
    prompter = ctx.prompter
    try:
        check = check_persona(draft)
        current = _display(draft.get(name, check.persona.model_dump(mode="json").get(name)))
        if name in LONG_TEXT_FIELDS:
            new_value = prompter.ask_multiline(f"{FIELD_LABELS[name]} de '{slug}'", initial=current)
            if new_value is None:
                return draft
        else:
            new_value = prompter.ask_line(f"Nuevo valor para {name} ({FIELD_LABELS[name]})", default=current)
        return cast_service.edit_field(draft, name, new_value)
    except Cancelled:
        return draft
    except InvalidInput as exc:
        prompter.warn(exc.message_es)
        return draft


def review_persona(
    ctx: Context,
    draft: dict[str, Any],
    existing: bool,
    situation_slug: str | None = None,
    allow_overwrite: bool = True,
) -> bool:
    """Edit a draft field by field. Saves only when every value is valid. True when saved.

    ``situation_slug`` only lets the test interview offer the situation context.
    ``allow_overwrite=False`` (duplicates) turns a slug that appeared meanwhile into a refusal.
    """
    prompter = ctx.prompter
    while True:
        slug = str(draft.get("slug", ""))  # the draft may change inside the loop
        check = check_persona(draft)
        ctx.console.print(review_table(draft, check))
        for line in cast_service.describe_issues(check):
            prompter.warn(f"! {line}")
        try:
            answer = prompter.ask_line(
                "Campo a editar (su nombre), 'entrevista' para probarlo, 'ok' para guardar, 'q' para cancelar",
                completions=[*REVIEW_FIELDS, "entrevista", "ok", "q"],
            ).lower()
        except Cancelled:
            ctx.say("Revisión cancelada: no se guardó nada.")
            return False
        if answer == "q":
            ctx.say("Revisión cancelada: no se guardó nada.")
            return False
        if answer == "entrevista":
            from .interview_screen import interview_screen

            if not ctx.require_model("interview a character"):
                continue
            try:
                draft = interview_screen(ctx, draft, situation_slug)
            except AppError as exc:
                ctx.error(exc)
            continue
        if answer == "ok":
            confirmed = dict(draft)
            for name in check.defaulted_fields:  # the user saw these defaults and confirmed them
                confirmed[name] = check.persona.model_dump(mode="json")[name]
            if existing and not prompter.confirm(f"¿Guardar los cambios sobre el personaje '{slug}'? (reemplaza el archivo)"):
                continue
            try:
                cast_service.save_reviewed(confirmed, overwrite=existing)
            except Conflict:
                if not allow_overwrite:
                    prompter.warn(f"El personaje '{slug}' ya existe: no se sobrescribe. Cancela y elige otro nombre.")
                    continue
                if prompter.confirm(f"El personaje '{slug}' ya existe. ¿Sobrescribirlo?"):
                    cast_service.save_reviewed(confirmed, overwrite=True)
                else:
                    continue
            except InvalidInput as exc:
                prompter.warn(exc.message_es)
                continue
            ctx.say(f"Personaje '{slug}' guardado y revisado.")
            return True
        if answer not in REVIEW_FIELDS:
            prompter.warn(f"Campo desconocido: '{answer}'.")
            continue
        draft = _edit_one_field(ctx, draft, answer)


def _status_rows(ctx: Context, slug: str) -> list[tuple[str, str]]:
    store = PersonaStore(resolve_layout())
    rows: list[tuple[str, str]] = []
    for agent in situation_service.get(slug).agents:
        try:
            check = store.load(agent)
        except (NotFound, InvalidInput):
            rows.append((agent, "FALTA: créalo o genéralo"))
            continue
        tags = [check.persona.name, check.persona.archetype]
        if not check.persona.params_reviewed:
            tags.append("parámetros sin revisar")
        rows.append((agent, " · ".join(tags)))
    return rows


def _show_status(ctx: Context, slug: str) -> None:
    table = Table(title="Elenco de la situación", box=box.SIMPLE_HEAD, title_justify="left")
    table.add_column("Agente", no_wrap=True)
    table.add_column("Estado")
    for agent, state in _status_rows(ctx, slug):
        table.add_row(escape(agent), escape(state), style="red" if state.startswith("FALTA") else None)
    ctx.console.print(table)


def generate_flow(ctx: Context, slug: str | None) -> None:
    if not ctx.require_model("generate characters"):
        return
    count = ctx.prompter.ask_int("¿Cuántos personajes generar?", 1, 12, default=4)
    with ctx.runtime() as runtime:
        with ctx.progress(verb="está generando el elenco") as progress:
            checks = cast_service.generate(count, runtime, progress=progress)
    ctx.say(f"Se generaron {len(checks)} personajes (sin revisar):")
    for check in checks:
        ctx.say(f"  {check.persona.slug}: {check.persona.name} ({check.persona.archetype})")
    if slug and ctx.prompter.confirm("¿Añadirlos a la situación?", default=True):
        for check in checks:
            situation_service.add_agent(slug, check.persona.slug)
        ctx.say("Añadidos a la situación.")


def propose_flow(ctx: Context, slug: str | None, initial: str = "") -> str | None:
    """Propose, review and save a persona. Returns its slug when saved, else None."""
    if not ctx.require_model("propose a character"):
        return None
    description = ctx.prompter.ask_multiline("Describe al personaje con tus palabras", initial=initial)
    if description is None:
        ctx.say("Descripción vacía: se cancela.")
        return None
    with ctx.runtime() as runtime:
        with ctx.progress(verb="está proponiendo el personaje") as progress:
            progress(1, 1, "personaje", "start")
            check = cast_service.propose_from_description(description, runtime)
    ctx.say(f"Propuesta lista: '{check.persona.slug}' (aún NO guardada). Revisa cada valor.")
    saved = review_persona(ctx, dict(check.raw), existing=False)
    if saved and slug and ctx.prompter.confirm("¿Añadirlo a la situación?", default=True):
        situation_service.add_agent(slug, check.persona.slug)
    return check.persona.slug if saved else None


def edit_flow(ctx: Context, slug: str | None, only_unreviewed: bool = False) -> None:
    listings, warnings = cast_service.list_personas()
    for warning in warnings:
        ctx.prompter.warn(warning)
    candidates = [item for item in listings if not only_unreviewed or not item.reviewed]
    if not candidates:
        ctx.say("No hay personajes que revisar." if only_unreviewed else "No hay personajes en el elenco.")
        return
    options = [
        (item.persona.slug, f"{item.persona.slug}: {item.persona.name}" + ("" if item.reviewed else "  (sin revisar)"))
        for item in candidates
    ]
    chosen = ctx.prompter.choose("¿Qué personaje?", options)
    check = PersonaStore(resolve_layout()).load(validate_slug(chosen))
    review_persona(ctx, dict(check.raw), existing=True, situation_slug=slug)


def _content(draft: dict[str, Any]) -> dict[str, Any]:
    """A draft without review bookkeeping, to tell a real change from a re-submitted value."""
    return {k: v for k, v in draft.items() if k not in ("params_reviewed", "updated_at")}


def duplicate_flow(ctx: Context, slug: str | None) -> None:
    """Clone a saved persona under a new name; the copy is reviewed and saved only by the review flow."""
    listings, warnings = cast_service.list_personas()
    for warning in warnings:
        ctx.prompter.warn(warning)
    if not listings:
        ctx.say("No hay personajes en el elenco para duplicar.")
        return
    options = [(item.persona.slug, f"{item.persona.slug}: {item.persona.name}") for item in listings]
    source = ctx.prompter.choose("¿Qué personaje duplicas?", options)
    new_name = ctx.prompter.ask_line("Nombre del nuevo personaje")
    draft = cast_service.duplicate_draft(source, new_name)
    ctx.say(f"El nuevo personaje se llamará '{draft['name']}' (identificador: {draft['slug']}).")
    ctx.say(
        f"Copia de '{source}': cambia lo que quieras antes de guardar "
        "(por ejemplo, baja la persuasibilidad para que sea más terco)."
    )
    saved = review_persona(ctx, draft, existing=False, situation_slug=slug, allow_overwrite=False)
    if saved and slug and ctx.prompter.confirm("¿Añadirlo a la situación?", default=True):
        situation_service.add_agent(slug, str(draft["slug"]))
        ctx.say("Añadido a la situación.")


def interview_flow(ctx: Context, slug: str) -> None:
    """Interview one agent of the situation (a test: nothing is saved unless the user asks)."""
    from .interview_screen import interview_screen

    if not ctx.require_model("interview a character"):
        return
    store = PersonaStore(resolve_layout())
    options: list[tuple[str, str]] = []
    for agent in situation_service.get(slug).agents:
        try:
            options.append((agent, f"{agent}: {store.load(agent).persona.name}"))
        except (NotFound, InvalidInput):
            continue
    if not options:
        ctx.say("La situación no tiene personajes que entrevistar.")
        return
    chosen = ctx.prompter.choose("¿A quién entrevistas?", options)
    original = dict(store.load(chosen).raw)
    edited = interview_screen(ctx, original, situation_slug=slug)
    if _content(edited) != _content(original) and ctx.prompter.confirm(
        "Has cambiado el personaje. ¿Revisarlo y guardarlo ahora?", default=True
    ):
        review_persona(ctx, edited, existing=True, situation_slug=slug)


def pick_flow(ctx: Context, slug: str) -> None:
    situation = situation_service.get(slug)
    for agent in pick_personas(ctx, exclude=situation.agents):
        situation_service.add_agent(slug, agent)
        ctx.say(f"Añadido: {agent}")


def cast_screen(ctx: Context, slug: str) -> None:
    """Menu of step 2 for a situation."""
    while True:
        ctx.breadcrumb(slug, "cast")
        try:
            _show_status(ctx, slug)
            choice = ctx.prompter.choose(
                "Paso 2 · Elenco",
                [
                    ("generar", "g) Generar con IA"),
                    ("crear", "c) Crear desde una descripción (la IA propone, tú revisas)"),
                    ("editar", "e) Editar campo a campo"),
                    ("revisar", "v) Revisar parámetros pendientes"),
                    ("elegir", "s) Elegir personajes existentes para esta situación"),
                    ("entrevistar", "i) Entrevistar a un personaje (prueba, no se guarda)"),
                    ("duplicar", "d) Duplicar un personaje (copia con otro nombre)"),
                ],
            )
        except Cancelled:
            return
        flows = {
            "generar": lambda: generate_flow(ctx, slug),
            "crear": lambda: propose_flow(ctx, slug),
            "editar": lambda: edit_flow(ctx, slug),
            "revisar": lambda: edit_flow(ctx, slug, only_unreviewed=True),
            "elegir": lambda: pick_flow(ctx, slug),
            "entrevistar": lambda: interview_flow(ctx, slug),
            "duplicar": lambda: duplicate_flow(ctx, slug),
        }
        try:
            guarded(ctx, flows[choice])
        except KeyboardInterrupt:
            ctx.say("Interrumpido. Lo que ya estaba guardado se conserva.")
        except AppError as exc:  # pragma: no cover - guarded() already handles it
            ctx.error(exc)
