"""Step 3 (Preparación), option ``l``: how the characters of a topic get on with each other."""

from __future__ import annotations

from rich.text import Text

from ...domain.relations import (
    MAX_NOTE_CHARS,
    RELATION_KIND_ES,
    SYMMETRIC_KINDS,
    Relation,
    RelationKind,
    kind_label,
)
from ...services import relations as relation_service
from ...services import situations as situation_service
from .. import texts
from ..console import agent_styles
from ..input import Cancelled
from ..render import relations_table
from .briefing_review import agent_names
from .context import Context, guarded
from .names import named

KIND_OPTIONS = [(kind.value, label) for kind, label in RELATION_KIND_ES.items()]
NOTE_PROMPT = texts.RELATIONS_NOTE_PROMPT


class _Confirmation:
    """Asks once per screen visit before the first edit, when a run already exists."""

    def __init__(self, ctx: Context, slug: str):
        self.ctx = ctx
        self.slug = slug
        self.done = False

    def ok(self) -> bool:
        if self.done:
            return True
        if situation_service.get(self.slug).current_run_id is not None and not self.ctx.prompter.confirm(
            texts.RELATIONS_WARNING
        ):
            return False
        self.done = True
        return True


def _show(ctx: Context, slug: str, names: dict[str, str]) -> list[Relation]:
    """Print the active relations and return them."""
    agents = situation_service.get(slug).agents
    stored = relation_service.get_relations(slug)
    active = stored.active(agents).relations
    if active:
        ctx.console.print(relations_table(active, {a: names.get(a, a) for a in agents}))
    else:
        ctx.say("Todavía no pusiste cómo se llevan los personajes (es opcional).")
    inactive = len(stored.relations) - len(active)
    if inactive:
        ctx.say(f"{inactive} relación(es) con personajes que ya no participan se guardan, pero no se usan.")
    return active


def _relation_label(relation: Relation, names: dict[str, str]) -> str:
    source = names.get(relation.source, relation.source)
    target = names.get(relation.target, relation.target)
    return f"{source} {kind_label(relation.kind)} {target}"


def _pick_relation(ctx: Context, active: list[Relation], names: dict[str, str], title: str) -> Relation:
    if not active:
        ctx.say("Todavía no hay nada que elegir.")
        raise Cancelled
    styles = agent_styles(names)
    options = []
    for r in active:
        label = Text()
        label.append(names.get(r.source, r.source), style=styles.get(r.source, ""))
        label.append(f" {kind_label(r.kind)} ")
        label.append(names.get(r.target, r.target), style=styles.get(r.target, ""))
        options.append((f"{r.source}>{r.target}", label))
    key = ctx.prompter.choose(title, options)
    return next(r for r in active if f"{r.source}>{r.target}" == key)


def _ask_note(ctx: Context, current: str = "") -> str:
    """A note of at most ``MAX_NOTE_CHARS``. Enter keeps ``current``; ``-`` clears it."""
    while True:
        suffix = f" (ahora dice: {current})" if current else ""
        answer = ctx.prompter.read(f"{NOTE_PROMPT}{suffix}: ").strip()
        if not answer:
            return current
        if answer == "-":
            return ""
        if len(answer) <= MAX_NOTE_CHARS:
            return answer
        ctx.prompter.warn(f"La nota tiene {len(answer)} letras; el máximo es {MAX_NOTE_CHARS}.")


def _add(ctx: Context, slug: str, names: dict[str, str], gate: _Confirmation) -> None:
    agents = situation_service.get(slug).agents
    source = ctx.prompter.choose("¿Quién siente algo hacia otro?", [(a, named(slug, a, names.get(a, a))) for a in agents])
    target = ctx.prompter.choose(
        f"¿Hacia quién? ({names.get(source, source)} …)",
        [(a, named(slug, a, names.get(a, a))) for a in agents if a != source],
    )
    kind = RelationKind(ctx.prompter.choose(f"Relación de {names.get(source, source)} con {names.get(target, target)}", KIND_OPTIONS))
    note = _ask_note(ctx)
    existing = relation_service.get_relations(slug).between(source, target)
    if existing is not None and not ctx.prompter.confirm(
        f"Ya hay una: {_relation_label(existing, names)}. ¿Quieres reemplazarla?"
    ):
        ctx.say("No se cambió nada.")
        return
    if not gate.ok():
        return
    relation_service.set_relation(slug, source, target, kind, note)
    ctx.say("Guardado.")
    if kind in SYMMETRIC_KINDS and relation_service.get_relations(slug).between(target, source) is None:
        if ctx.prompter.confirm(
            f"¿Pongo lo mismo al revés, de {names.get(target, target)} hacia {names.get(source, source)}?"
        ):
            relation_service.set_relation(slug, target, source, kind, note)
            ctx.say("Guardado también al revés.")


def _edit(ctx: Context, slug: str, names: dict[str, str], active: list[Relation], gate: _Confirmation) -> None:
    relation = _pick_relation(ctx, active, names, "¿Cuál quieres cambiar?")
    kind = RelationKind(
        ctx.prompter.choose(
            f"Relación de {names.get(relation.source, relation.source)} con {names.get(relation.target, relation.target)}",
            KIND_OPTIONS,
            default=relation.kind.value,
        )
    )
    note = _ask_note(ctx, relation.note)
    if not gate.ok():
        return
    relation_service.set_relation(slug, relation.source, relation.target, kind, note)
    ctx.say("Guardado.")


def _remove(ctx: Context, slug: str, names: dict[str, str], active: list[Relation], gate: _Confirmation) -> None:
    relation = _pick_relation(ctx, active, names, "¿Cuál quieres quitar?")
    if not ctx.prompter.confirm(f"¿Quitar «{_relation_label(relation, names)}»?"):
        return
    if not gate.ok():
        return
    relation_service.clear_relation(slug, relation.source, relation.target)
    ctx.say("Quitada.")


def _review_proposals(
    ctx: Context, slug: str, names: dict[str, str], proposals: list[Relation], gate: _Confirmation
) -> None:
    """One at a time: accept, discard or edit. Nothing is saved until the user accepts it."""
    saved = 0
    for number, proposal in enumerate(proposals, start=1):
        current = proposal
        while True:
            ctx.say(f"Idea {number} de {len(proposals)}")
            ctx.console.print(relations_table([current], {a: names.get(a, a) for a in situation_service.get(slug).agents}))
            choice = ctx.prompter.choose(
                "¿Qué haces con esta idea?",
                [("accept", "s) Aceptarla"), ("discard", "n) Descartarla"), ("edit", "e) Cambiarla")],
                allow_back=False,
            )
            if choice == "discard":
                break
            if choice == "edit":
                kind = RelationKind(
                    ctx.prompter.choose("Relación", KIND_OPTIONS, default=current.kind.value)
                )
                current = current.model_copy(
                    update={"kind": kind, "note": _ask_note(ctx, current.note), "origin": "user"}
                )
                continue
            if not gate.ok():
                return
            if relation_service.accept_proposals(slug, [current]):
                saved += 1
                ctx.say("Aceptada y guardada.")
            else:
                ctx.say("Esa pareja ya tiene algo que pusiste tú: no se cambió.")
            break
    ctx.say(f"Ideas aceptadas: {saved} de {len(proposals)}.")


def _propose(ctx: Context, slug: str, names: dict[str, str], gate: _Confirmation) -> None:
    if not ctx.require_model("propose relations"):
        return
    ctx.say(
        "La IA verá la descripción del tema y el nombre, el tipo de persona y los valores de cada personaje. "
        "No verá lo que solo sabe cada uno."
    )
    progress = ctx.progress({"relaciones": "La IA"}, verb="está pensando cómo se llevan")
    try:
        with ctx.runtime() as runtime, progress:
            progress(1, 1, "relaciones", "start")
            proposals, warnings = relation_service.propose_relations(slug, runtime)
    except KeyboardInterrupt:
        ctx.say("Paraste el trabajo de la IA. No se guardó nada.")
        return
    for warning in warnings:
        ctx.prompter.warn(warning)
    if not proposals:
        ctx.say("La IA no propuso nada nuevo.")
        return
    _review_proposals(ctx, slug, names, proposals, gate)


def relations_screen(ctx: Context, slug: str) -> None:
    """Add, edit, remove and propose relations. Every action saves as it goes."""
    names = agent_names(slug)
    gate = _Confirmation(ctx, slug)
    while True:
        ctx.say()
        active = _show(ctx, slug, names)
        try:
            choice = ctx.prompter.choose(
                "Cómo se llevan entre ellos (opcional)",
                [
                    ("add", "a) Añadir"),
                    ("edit", "e) Cambiar"),
                    ("remove", "x) Quitar"),
                    ("propose", "p) Que la IA proponga"),
                ],
            )
        except Cancelled:
            return
        if choice == "add":
            guarded(ctx, lambda: _add(ctx, slug, names, gate))
        elif choice == "edit":
            guarded(ctx, lambda: _edit(ctx, slug, names, active, gate))  # noqa: B023 (runs immediately)
        elif choice == "remove":
            guarded(ctx, lambda: _remove(ctx, slug, names, active, gate))  # noqa: B023 (runs immediately)
        else:
            guarded(ctx, lambda: _propose(ctx, slug, names, gate))


__all__ = ["relations_screen"]
