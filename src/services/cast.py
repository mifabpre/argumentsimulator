"""Cast use cases: generate, propose from a description, review and save personas."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from ..domain._util import utc_now_iso
from ..domain.persona import (
    ALL_PARAMS,
    NUMERIC_PARAMS,
    Persona,
    PersonaCheck,
    check_persona,
)
from ..errors import Conflict, InvalidInput, LLMError
from ..llm.parsing import extract_json_array, extract_json_object
from ..llm.port import LLMRuntime
from ..llm.prompts import build_cast_prompt, build_persona_proposal_prompt
from ..storage.paths import DataLayout, slug_from_input, slugify, validate_slug
from ..storage.personas import PersonaStore
from ..storage.situations import SituationStore
from ._common import MAX_AGENTS, ProgressCallback, notify, resolve_layout

logger = logging.getLogger(__name__)

TEXT_FIELDS = ("name", "archetype", "description", "speaking_style", "background")
LIST_FIELDS = ("values", "red_lines")
EDITABLE_FIELDS = (*TEXT_FIELDS, *LIST_FIELDS, *ALL_PARAMS)


@dataclass
class PersonaListing:
    check: PersonaCheck
    used_by: list[str] = field(default_factory=list)

    @property
    def persona(self) -> Persona:
        return self.check.persona

    @property
    def reviewed(self) -> bool:
        return self.check.persona.params_reviewed


def _unique_slug(raw: str, taken: set[str]) -> str:
    """Slugify a model-provided slug and make it valid and unique within ``taken``."""
    try:
        cleaned = slugify(raw)
    except InvalidInput:
        cleaned = "persona"
    try:
        validate_slug(cleaned)
    except InvalidInput:  # reserved system names such as "con"
        cleaned = f"{cleaned}-1"
    candidate = cleaned
    counter = 2
    while candidate in taken:
        candidate = f"{cleaned}-{counter}"
        counter += 1
    taken.add(candidate)
    return candidate


def check_all(layout: DataLayout | None = None) -> tuple[dict[str, PersonaCheck], list[str]]:
    """Every loadable persona with its issues, plus warnings for skipped files."""
    return PersonaStore(resolve_layout(layout)).load_all()


def list_personas(layout: DataLayout | None = None) -> tuple[list[PersonaListing], list[str]]:
    """Personas sorted by slug with the situations that use them, plus skipped-file warnings."""
    layout = resolve_layout(layout)
    checks, warnings = PersonaStore(layout).load_all()
    usage: dict[str, list[str]] = {}
    situations = SituationStore(layout)
    for slug in situations.list_slugs():
        try:
            agents = situations.get(slug).agents
        except Exception:  # a damaged situation must not break the persona list
            continue
        for agent in agents:
            usage.setdefault(agent, []).append(slug)
    listings = [PersonaListing(checks[s], usage.get(s, [])) for s in sorted(checks)]
    return listings, warnings


def generate(
    count: int,
    runtime: LLMRuntime,
    progress: ProgressCallback | None = None,
    layout: DataLayout | None = None,
) -> list[PersonaCheck]:
    """Generate ``count`` personas, saved as not reviewed. Existing files are never overwritten."""
    if not 1 <= count <= MAX_AGENTS:
        raise InvalidInput(f"El número de personajes debe estar entre 1 y {MAX_AGENTS}.")
    layout = resolve_layout(layout)
    store = PersonaStore(layout)

    notify(progress, 1, 1, "cast", "start")
    try:
        raw = runtime.one_shot(build_cast_prompt(count))
    except LLMError:
        notify(progress, 1, 1, "cast", "failed")
        raise
    items = extract_json_array(raw)
    if not items:
        notify(progress, 1, 1, "cast", "failed")
        raise LLMError("El modelo no devolvió un array JSON de personajes. Reintenta el comando.", code="llm_bad_json")

    taken = set(store.load_all()[0])
    results: list[PersonaCheck] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        draft = dict(item)
        draft["slug"] = _unique_slug(str(draft.get("slug") or draft.get("name") or ""), taken)
        draft["params_reviewed"] = False
        try:
            check = check_persona(draft)
        except ValidationError as exc:
            logger.warning("generated persona skipped: %s", exc)
            continue
        check.persona.updated_at = utc_now_iso()
        store.save(check.persona, overwrite=False)
        results.append(check)
    if not results:
        notify(progress, 1, 1, "cast", "failed")
        raise LLMError("No se pudieron analizar personajes válidos de la salida del modelo.")
    notify(progress, 1, 1, "cast", "ok")
    return results


def propose_from_description(
    description: str,
    runtime: LLMRuntime,
    layout: DataLayout | None = None,
) -> PersonaCheck:
    """One LLM call: a complete persona draft for the user to review. NOT saved."""
    if not description or not description.strip():
        raise InvalidInput("La descripción del personaje no puede estar vacía.")
    layout = resolve_layout(layout)
    raw = runtime.one_shot(build_persona_proposal_prompt(description))
    payload = extract_json_object(raw)
    if payload is None:
        raise LLMError("El modelo no devolvió un objeto JSON de personaje. Reintenta.", code="llm_bad_json")
    taken = set(PersonaStore(layout).load_all()[0])
    draft = dict(payload)
    draft["slug"] = _unique_slug(str(draft.get("slug") or draft.get("name") or ""), taken)
    if not str(draft.get("description") or "").strip():
        draft["description"] = description.strip()
    draft["params_reviewed"] = False
    try:
        return check_persona(draft)
    except ValidationError as exc:
        raise LLMError(f"La propuesta del modelo no es un personaje válido: {exc}") from exc


def describe_issues(check: PersonaCheck) -> list[str]:
    """Spanish lines for every problem that blocks saving (issues and missing parameters)."""
    lines = [issue.message_es for issue in check.issues]
    lines += [f"{name}: falta el valor; indícalo antes de guardar." for name in check.defaulted_fields]
    return lines


def save_reviewed(
    persona_dict: dict[str, Any],
    overwrite: bool = False,
    layout: DataLayout | None = None,
) -> Persona:
    """Validate a reviewed persona and save it with ``params_reviewed=True``.

    Any issue (invalid, out-of-range or missing parameter) raises ``InvalidInput`` listing
    them all; nothing is clamped on the user's behalf. Unknown extra fields are kept.
    """
    layout = resolve_layout(layout)
    try:
        check = check_persona(persona_dict)
    except ValidationError as exc:
        raise InvalidInput(f"El personaje no es válido: {exc}") from exc
    problems = describe_issues(check)
    if problems:
        raise InvalidInput("No se puede guardar el personaje:\n- " + "\n- ".join(problems))
    persona = check.persona
    validate_slug(persona.slug)
    persona.params_reviewed = True
    persona.updated_at = utc_now_iso()
    PersonaStore(layout).save(persona, overwrite=overwrite)
    return persona


def edit_field(draft: dict[str, Any], field_name: str, raw_value: str) -> dict[str, Any]:
    """Return a copy of ``draft`` with one field replaced by the user's text.

    Numeric parameters and the argument style keep the raw text so ``check_persona`` can
    report an invalid value instead of it being fixed silently.
    """
    if field_name == "slug":
        raise InvalidInput("El identificador (slug) no se puede cambiar.", code="field_locked")
    if field_name not in EDITABLE_FIELDS:
        raise InvalidInput(
            f"Campo desconocido: '{field_name}'. Campos: {', '.join(EDITABLE_FIELDS)}."
        )
    updated = dict(draft)
    if field_name in LIST_FIELDS:
        parts = [part.strip() for part in re.split(r"[;\n]", raw_value)]
        updated[field_name] = [part for part in parts if part]
    elif field_name in NUMERIC_PARAMS:
        text = raw_value.strip()
        try:
            updated[field_name] = int(text)
        except ValueError:
            updated[field_name] = text
    else:
        updated[field_name] = raw_value.strip()
    updated["params_reviewed"] = False
    return updated


def duplicate_draft(
    source_slug: str,
    new_name: str,
    new_slug: str | None = None,
    layout: DataLayout | None = None,
) -> dict[str, Any]:
    """A draft that clones a saved persona under a new name and slug. Nothing is saved.

    Every other field, extra fields included, is kept. The draft has ``params_reviewed=False``,
    ``cloned_from=source_slug`` and no ``updated_at``. The user reviews it and only
    ``save_reviewed`` writes it. An existing target slug is a ``Conflict``.
    """
    layout = resolve_layout(layout)
    store = PersonaStore(layout)
    source = store.load(source_slug)
    name = new_name.strip()
    if not name:
        raise InvalidInput("El nombre del nuevo personaje no puede estar vacío.")
    slug = slug_from_input(new_slug if new_slug and new_slug.strip() else name)
    if store.exists(slug):
        raise Conflict(f"El personaje '{slug}' ya existe.")
    draft = dict(source.raw)
    draft["slug"] = slug
    draft["name"] = name
    draft["params_reviewed"] = False
    draft["cloned_from"] = source.persona.slug
    draft.pop("updated_at", None)
    return draft


def save_new_unreviewed(draft: dict[str, Any], layout: DataLayout | None = None) -> Persona:
    """Save a NEW persona draft at once as NOT reviewed (like ``generate``). Never overwrites.

    The user can still review it later; the review is then an edit of an existing persona.
    """
    return save_duplicate_unreviewed(draft, layout)


def save_duplicate_unreviewed(draft: dict[str, Any], layout: DataLayout | None = None) -> Persona:
    """Save a duplicate draft as NOT reviewed. Never overwrites."""
    layout = resolve_layout(layout)
    try:
        persona = check_persona(draft).persona
    except ValidationError as exc:
        raise InvalidInput(f"El personaje no es válido: {exc}") from exc
    validate_slug(persona.slug)
    persona.params_reviewed = False
    persona.updated_at = utc_now_iso()
    PersonaStore(layout).save(persona, overwrite=False)
    return persona
