"""Step 2 (Personajes): one screen to generate, create from a description, edit and review characters."""

from __future__ import annotations

from typing import Any

from rich import box
from rich.markup import escape
from rich.table import Table

from ...domain.persona import ALL_PARAMS, check_persona
from ...errors import AppError, Conflict, InvalidInput, NotFound
from ...services import cast as cast_service
from ...services import situations as situation_service
from ...services._common import resolve_layout
from ...storage.paths import validate_slug
from ...storage.personas import PersonaStore
from .. import texts
from ..friendly import friendly
from ..input import Cancelled
from .context import Context, guarded, went_back
from .guided import GuidedOption, guided_choice
from .names import persona_name, plain_warnings
from .situation_screen import pick_personas

REVIEW_FIELDS: tuple[str, ...] = (
    "name", "archetype", "description", "values", "speaking_style", "red_lines", "background", *ALL_PARAMS,
)
FIELD_LABELS: dict[str, str] = {
    "name": "nombre",
    "archetype": "tipo de persona",
    "description": "descripción",
    "values": "valores (separa con ;)",
    "speaking_style": "cómo habla",
    "red_lines": "lo que no acepta (separa con ;)",
    "background": "su historia",
    "persuasibility": "cuánto se deja convencer (0-10)",
    "assertiveness": "cómo defiende su idea (0-10)",
    "verbosity": "cuánto habla (0-10)",
    "emotionality": "razón o sentimiento (0-10)",
    "argument_style": "cómo convence (lógico, anecdótico, de autoridad o ético)",
}
LONG_TEXT_FIELDS = ("description", "background")


def _display(value: Any) -> str:
    if isinstance(value, list):
        return "; ".join(str(v) for v in value)
    return "" if value is None else str(value)


def review_table(draft: dict[str, Any], check: Any) -> Table:
    table = Table(title=f"Revisa a {check.persona.name}", box=box.SIMPLE_HEAD, title_justify="left")
    table.add_column("Nº", justify="right", no_wrap=True)
    table.add_column("Qué es")
    table.add_column("Valor")
    persona_data = check.persona.model_dump(mode="json")
    for number, name in enumerate(REVIEW_FIELDS, start=1):
        value = _display(draft.get(name, persona_data.get(name)))
        bad = any(issue.field == name for issue in check.issues)
        note = "  (valor inicial: confírmalo o cámbialo)" if name in check.defaulted_fields else ""
        style = "yellow" if bad or note else None
        table.add_row(str(number), FIELD_LABELS[name], f"{escape(value)}{note}", style=style)
    return table


def field_from_answer(answer: str) -> str | None:
    """A field key from a typed number or from the internal key (a hidden shortcut), else ``None``."""
    text = answer.strip().lower()
    if text.isdigit() and 1 <= int(text) <= len(REVIEW_FIELDS):
        return REVIEW_FIELDS[int(text) - 1]
    return text if text in REVIEW_FIELDS else None


def _issue_lines(check: Any) -> list[str]:
    """What blocks saving, in plain words: the issues and the fields that still have no value."""
    lines = [issue.message_es for issue in check.issues]
    lines += [
        f"Falta confirmar {FIELD_LABELS[name].split(' (')[0]}: si guardas así, se queda el valor inicial."
        for name in check.defaulted_fields
    ]
    return lines


def _edit_one_field(ctx: Context, draft: dict[str, Any], name: str) -> dict[str, Any]:
    """Ask for a new value of one field. Returns the (possibly changed) draft; never saves."""
    prompter = ctx.prompter
    try:
        check = check_persona(draft)
        current = _display(draft.get(name, check.persona.model_dump(mode="json").get(name)))
        if name in LONG_TEXT_FIELDS:
            new_value = prompter.ask_multiline(f"{FIELD_LABELS[name]} de {check.persona.name}", initial=current)
            if new_value is None:
                return draft
        else:
            new_value = prompter.ask_line(f"Nuevo valor para: {FIELD_LABELS[name]}", default=current)
        return cast_service.edit_field(draft, name, new_value)
    except Cancelled:
        return draft
    except InvalidInput as exc:
        prompter.warn(friendly(exc).text)
        return draft


def review_persona(
    ctx: Context,
    draft: dict[str, Any],
    existing: bool,
    situation_slug: str | None = None,
    allow_overwrite: bool = True,
    fresh: bool = False,
) -> bool:
    """Edit a draft field by field. Saves only when every value is valid. True when saved.

    ``situation_slug`` only lets the test interview offer the situation context.
    ``allow_overwrite=False`` (duplicates) turns a slug that appeared meanwhile into a refusal.
    """
    prompter = ctx.prompter
    while True:
        check = check_persona(draft)
        name = check.persona.name
        ctx.console.print(review_table(draft, check))
        for line in _issue_lines(check):
            prompter.warn(f"! {line}")
        try:
            answer = prompter.ask_line(
                "Escribe el número de lo que quieres cambiar. Escribe G para guardar, "
                "P para probarlo con preguntas o S para salir sin guardar",
                completions=[*REVIEW_FIELDS, "entrevista", "ok", "q"],
            ).lower()
        except Cancelled:
            ctx.say("Saliste sin guardar. No se guardó nada.")
            return False
        if answer in ("q", "s", "salir"):
            ctx.say("Saliste sin guardar. No se guardó nada.")
            return False
        if answer in ("entrevista", "p", "probar"):
            from .interview_screen import interview_screen

            if not ctx.require_model("interview a character"):
                continue
            try:
                draft = interview_screen(ctx, draft, situation_slug)
            except AppError as exc:
                ctx.error(exc)
            continue
        if answer in ("ok", "g", "guardar"):
            confirmed = dict(draft)
            for field_name in check.defaulted_fields:  # the user saw these defaults and confirmed them
                confirmed[field_name] = check.persona.model_dump(mode="json")[field_name]
            question = (
                f"¿Guardar a {name} como lo ves ahora?"
                if fresh
                else f"¿Guardar los cambios de {name}? Reemplaza lo que tenías guardado."
            )
            if existing and not prompter.confirm(question):
                continue
            try:
                cast_service.save_reviewed(confirmed, overwrite=existing)
            except Conflict:
                if not allow_overwrite:
                    prompter.warn(f"Ya existe un personaje llamado {name}. No se reemplaza. Sal y elige otro nombre.")
                    continue
                if prompter.confirm(f"Ya existe un personaje llamado {name}. ¿Quieres reemplazarlo?"):
                    cast_service.save_reviewed(confirmed, overwrite=True)
                else:
                    continue
            except InvalidInput as exc:
                prompter.warn(friendly(exc).text)
                continue
            ctx.say(f"Guardé a {name}. Ya está revisado.")
            return True
        field_name = field_from_answer(answer)
        if field_name is None:
            prompter.warn("No entendí esa opción. Escribe el número de lo que quieres cambiar.")
            continue
        draft = _edit_one_field(ctx, draft, field_name)


def _status_rows(ctx: Context, slug: str) -> list[tuple[str, str]]:
    store = PersonaStore(resolve_layout())
    rows: list[tuple[str, str]] = []
    for agent in situation_service.get(slug).agents:
        try:
            check = store.load(agent)
        except (NotFound, InvalidInput):
            rows.append((texts.display_name(agent), "Falta crear este personaje."))
            continue
        tags = [check.persona.archetype]
        if not check.persona.params_reviewed:
            tags.append("falta que lo mires")
        rows.append((check.persona.name, " · ".join(tag for tag in tags if tag)))
    return rows


def _show_status(ctx: Context, slug: str) -> None:
    table = Table(title="Personajes de este tema", box=box.SIMPLE_HEAD, title_justify="left")
    table.add_column("Nombre", no_wrap=True)
    table.add_column("Estado")
    for name, state in _status_rows(ctx, slug):
        table.add_row(escape(name), escape(state), style="red" if state.startswith("Falta crear") else None)
    ctx.console.print(table)


def generate_flow(ctx: Context, slug: str | None) -> None:
    if not ctx.require_model("generate characters"):
        return
    count = ctx.prompter.ask_int("¿Cuántos personajes quieres que cree la IA?", 1, 12, default=4)
    ctx.say(f"La IA va a inventar {count} personajes. No cierres la ventana.")
    with ctx.runtime() as runtime:
        with ctx.progress(verb="está creando personajes") as progress:
            checks = cast_service.generate(count, runtime, progress=progress)
    ctx.say(f"La IA creó {len(checks)} personajes (todavía sin mirar):")
    for check in checks:
        ctx.say(f"  {check.persona.name} ({check.persona.archetype})")
    if slug and ctx.prompter.confirm("¿Añadirlos a este tema?", default=True):
        for check in checks:
            situation_service.add_agent(slug, check.persona.slug)
        ctx.say("Añadidos al tema.")
    ctx.say(texts.GENERATE_DONE)
    try:
        ctx.prompter.read("")
    except Cancelled:
        ctx.say("Cuando quieras, míralos desde 'Mirar los personajes que faltan'.")
        return
    for position, check in enumerate(checks):
        if not review_persona(ctx, dict(check.raw), existing=True, situation_slug=slug, fresh=True):
            rest = len(checks) - position - 1
            if rest and not ctx.prompter.confirm(
                f"¿Quieres seguir mirando a los demás ({rest})? Si dices que no, los miras después en Personajes.",
                default=True,
            ):
                ctx.say("Está bien. Los demás quedan para revisar después.")
                return


def propose_flow(ctx: Context, slug: str | None, initial: str = "") -> str | None:
    """Propose, review and save a character. Returns its slug when saved, else None."""
    if not ctx.require_model("propose a character"):
        return None
    description = ctx.prompter.ask_multiline("Describe al personaje con tus palabras", initial=initial)
    if description is None:
        ctx.say("No escribiste nada. No se creó nada.")
        return None
    with ctx.runtime() as runtime:
        with ctx.progress(verb="está inventando al personaje") as progress:
            progress(1, 1, "personaje", "start")
            check = cast_service.propose_from_description(description, runtime)
    ctx.say(f"La IA te propone este personaje: {check.persona.name}. Todavía no está guardado. Revisa y cambia lo que quieras.")
    saved = review_persona(ctx, dict(check.raw), existing=False)
    if saved and slug and ctx.prompter.confirm("¿Añadirlo a este tema?", default=True):
        situation_service.add_agent(slug, check.persona.slug)
    return check.persona.slug if saved else None


def edit_flow(ctx: Context, slug: str | None, only_unreviewed: bool = False) -> None:
    listings, warnings = cast_service.list_personas()
    for warning in plain_warnings(warnings):
        ctx.prompter.warn(warning)
    candidates = [item for item in listings if not only_unreviewed or not item.reviewed]
    if not candidates:
        ctx.say("No hay personajes que mirar." if only_unreviewed else "Todavía no tienes personajes.")
        return
    options = [
        (item.persona.slug, item.persona.name + ("" if item.reviewed else "  (falta mirarlo)"))
        for item in candidates
    ]
    chosen = ctx.prompter.choose("¿Qué personaje?", options)
    check = PersonaStore(resolve_layout()).load(validate_slug(chosen))
    review_persona(ctx, dict(check.raw), existing=True, situation_slug=slug)


def _content(draft: dict[str, Any]) -> dict[str, Any]:
    """A draft without review bookkeeping, to tell a real change from a re-submitted value."""
    return {k: v for k, v in draft.items() if k not in ("params_reviewed", "updated_at")}


def duplicate_flow(ctx: Context, slug: str | None) -> None:
    """Clone a saved character under a new name; the copy is reviewed and saved only by the review flow."""
    listings, warnings = cast_service.list_personas()
    for warning in plain_warnings(warnings):
        ctx.prompter.warn(warning)
    if not listings:
        ctx.say("Todavía no tienes personajes para copiar.")
        return
    options = [(item.persona.slug, item.persona.name) for item in listings]
    source = ctx.prompter.choose("¿Qué personaje copias?", options)
    source_name = persona_name(source)
    new_name = ctx.prompter.ask_line("¿Cómo se llamará el nuevo personaje?")
    draft = cast_service.duplicate_draft(source, new_name)
    ctx.say(f"El nuevo personaje se llamará '{draft['name']}'.")
    ctx.say(
        f"Haz una copia de {source_name} y cambia lo que quieras. "
        "Por ejemplo, haz que se deje convencer menos."
    )
    saved = review_persona(ctx, draft, existing=False, situation_slug=slug, allow_overwrite=False)
    if saved and slug and ctx.prompter.confirm("¿Añadirlo a este tema?", default=True):
        situation_service.add_agent(slug, str(draft["slug"]))
        ctx.say("Añadido al tema.")


def interview_flow(ctx: Context, slug: str) -> None:
    """Interview one character of the topic (a test: nothing is saved unless the user asks)."""
    from .interview_screen import interview_screen

    if not ctx.require_model("interview a character"):
        return
    store = PersonaStore(resolve_layout())
    options: list[tuple[str, str]] = []
    for agent in situation_service.get(slug).agents:
        try:
            options.append((agent, store.load(agent).persona.name))
        except (NotFound, InvalidInput):
            continue
    if not options:
        ctx.say("Este tema todavía no tiene personajes para probar.")
        return
    chosen = ctx.prompter.choose("¿A quién le haces preguntas?", options)
    original = dict(store.load(chosen).raw)
    edited = interview_screen(ctx, original, situation_slug=slug)
    if _content(edited) != _content(original) and ctx.prompter.confirm(
        "Cambiaste al personaje. ¿Quieres mirarlo y guardarlo ahora?", default=True
    ):
        review_persona(ctx, edited, existing=True, situation_slug=slug)


def pick_flow(ctx: Context, slug: str) -> None:
    situation = situation_service.get(slug)
    for agent in pick_personas(ctx, exclude=situation.agents):
        situation_service.add_agent(slug, agent)
        ctx.say(f"Añadido: {persona_name(agent)}")


def _create_with_ai(ctx: Context, slug: str) -> None:
    """"Crear personajes con ayuda de la IA": invent several, or describe one in your own words."""
    how = ctx.prompter.choose(
        texts.CAST_HOW_QUESTION,
        [("generar", texts.CAST_HOW_INVENT), ("crear", texts.CAST_HOW_DESCRIBE)],
        help_text=texts.HELP_BY_SCREEN["cast"],
    )
    if how == "generar":
        generate_flow(ctx, slug)
    else:
        propose_flow(ctx, slug)


# Old letters and old words keep working as hidden shortcuts (research.md 11.5).
CAST_ALIASES = {
    "g": "generar", "c": "crear", "e": "editar", "v": "revisar", "s": "elegir", "i": "entrevistar",
    "d": "duplicar", "generar": "generar", "crear": "crear", "editar": "editar", "revisar": "revisar",
    "elegir": "elegir", "entrevistar": "entrevistar", "duplicar": "duplicar",
}


def cast_screen(ctx: Context, slug: str) -> None:
    """Menu of step 2 for a topic."""
    while True:
        ctx.breadcrumb(slug, "cast")
        try:
            _show_status(ctx, slug)
            choice = guided_choice(
                ctx,
                "cast",
                [GuidedOption("ia", texts.CAST_MAKE_WITH_AI), GuidedOption("elegir", texts.CAST_USE_EXISTING)],
                [
                    GuidedOption("editar", texts.CAST_EDIT),
                    GuidedOption("revisar", texts.CAST_PENDING),
                    GuidedOption("entrevistar", texts.CAST_INTERVIEW),
                    GuidedOption("duplicar", texts.CAST_COPY),
                ],
                CAST_ALIASES,
                title=texts.CAST_TITLE,
            )
        except Cancelled as exc:
            went_back(ctx, exc)
            return
        flows = {
            "ia": lambda: _create_with_ai(ctx, slug),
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
            ctx.say(texts.INTERRUPTED_LINE)
