"""Situation metadata (``situation.json``)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .debate import DebateConfig
from .overrides import AgentOverride, OverrideSet


class Situation(BaseModel):
    model_config = ConfigDict(extra="allow")

    schema_version: int = 2
    slug: str
    title: str = ""
    agents: list[str] = Field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""
    current_run_id: str | None = None
    debate_defaults: DebateConfig = Field(default_factory=DebateConfig)
    migrated_from: str | None = None
    duplicated_from: str | None = None
    # Slug of the built-in template this situation started from (None for every other one).
    template: str | None = None


__all__ = ["AgentOverride", "OverrideSet", "Situation"]
