"""Per-situation partial overrides: the user fixes some fields, the LLM fills the rest."""

from __future__ import annotations

from ..domain.overrides import AgentOverride, OverrideSet
from ..domain.stance import try_normalize_stance
from ..errors import InvalidInput
from ..storage.paths import DataLayout, validate_slug
from ..storage.situations import SituationStore
from ._common import resolve_layout

OVERRIDE_FIELDS = ("stance", "confidence", "opinion")


def get_overrides(situation: str, layout: DataLayout | None = None) -> OverrideSet:
    store = SituationStore(resolve_layout(layout))
    store.get(situation)
    return store.load_overrides(situation)


def set_override(
    situation: str,
    agent: str,
    stance: str | None = None,
    confidence: int | None = None,
    opinion: str | None = None,
    layout: DataLayout | None = None,
) -> AgentOverride:
    """Fix one or more fields for an agent; fields not given keep their current override."""
    store = SituationStore(resolve_layout(layout))
    current = store.get(situation)
    agent = validate_slug(agent)
    if agent not in current.agents:
        raise InvalidInput(f"'{agent}' no pertenece a la situación '{situation}'.")
    if stance is None and confidence is None and opinion is None:
        raise InvalidInput("Indica al menos un campo que fijar: postura, confianza u opinión.")

    new_stance: str | None = None
    if stance is not None:
        new_stance = try_normalize_stance(stance)
        if new_stance is None:
            raise InvalidInput(
                f"Postura no válida: {stance!r}. Usa 'a favor', 'en contra' o 'abstencion'."
            )
    if confidence is not None and (
        isinstance(confidence, bool) or not isinstance(confidence, int) or not 0 <= confidence <= 100
    ):
        raise InvalidInput(f"Confianza no válida: {confidence!r}. Debe ser un entero de 0 a 100.")
    if opinion is not None and not opinion.strip():
        raise InvalidInput("La opinión fijada no puede estar vacía.")

    overrides = store.load_overrides(situation)
    existing = overrides.for_agent(agent)
    merged = existing.model_copy(
        update={
            "stance": new_stance if new_stance is not None else existing.stance,
            "confidence": confidence if confidence is not None else existing.confidence,
            "opinion": opinion.strip() if opinion is not None else existing.opinion,
        }
    )
    overrides.agents[agent] = merged
    store.save_overrides(situation, overrides)
    return merged


def clear_override(
    situation: str,
    agent: str,
    field: str | None = None,
    layout: DataLayout | None = None,
) -> None:
    """Remove one field (or every field when ``field`` is ``None``) of an agent's override."""
    store = SituationStore(resolve_layout(layout))
    store.get(situation)
    agent = validate_slug(agent)
    if field is not None and field not in OVERRIDE_FIELDS:
        raise InvalidInput(f"Campo desconocido: '{field}'. Campos: {', '.join(OVERRIDE_FIELDS)}.")
    overrides = store.load_overrides(situation)
    if agent not in overrides.agents:
        return
    if field is None:
        del overrides.agents[agent]
    else:
        overrides.agents[agent] = overrides.agents[agent].model_copy(update={field: None})
    store.save_overrides(situation, overrides)
