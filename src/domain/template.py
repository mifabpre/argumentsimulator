"""Situation templates: data files shipped in the package (never code)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .debate import DebateConfig

# The only DebateConfig fields a template may set (R-TPL-3).
TEMPLATE_CONFIG_FIELDS = ("min_turns_per_agent", "max_rounds", "plenary", "plenary_turns_per_agent")
GAP_MARKER = "[["


class TemplateRole(BaseModel):
    """A suggested role. It guides the persona picker only; it is never stored or prompted."""

    model_config = ConfigDict(extra="allow")

    key: str
    label_es: str
    archetype_hint: str = ""
    description_hint: str = ""


class SituationTemplate(BaseModel):
    model_config = ConfigDict(extra="allow")

    schema_version: int = 1
    slug: str
    title_es: str
    description_es: str = ""
    brief_skeleton: str
    roles: list[TemplateRole] = Field(min_length=2, max_length=12)
    debate_defaults: dict[str, Any] = Field(default_factory=dict)

    @field_validator("debate_defaults")
    @classmethod
    def _check_defaults(cls, value: dict[str, Any]) -> dict[str, Any]:
        unknown = sorted(set(value) - set(TEMPLATE_CONFIG_FIELDS))
        if unknown:
            raise ValueError(f"campos de configuración no permitidos: {', '.join(unknown)}")
        DebateConfig.model_validate(value)  # raises a ValidationError on a bad value
        return value

    def debate_config(self) -> DebateConfig:
        return DebateConfig.model_validate(self.debate_defaults)


__all__ = ["GAP_MARKER", "TEMPLATE_CONFIG_FIELDS", "SituationTemplate", "TemplateRole"]
