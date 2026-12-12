"""Per-situation, per-character partial overrides (re-exported by ``domain.situation``)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

OverrideStance = Literal["a favor", "en contra", "abstencion"]


class AgentOverride(BaseModel):
    """Fields the user fixed for one agent. ``None`` means "let the LLM decide"."""

    model_config = ConfigDict(extra="allow")

    stance: OverrideStance | None = None
    confidence: int | None = Field(default=None, ge=0, le=100)
    opinion: str | None = None

    @property
    def empty(self) -> bool:
        return self.stance is None and self.confidence is None and self.opinion is None

    @property
    def complete(self) -> bool:
        """True when stance, confidence and opinion are all fixed (no LLM call needed)."""
        return not (self.stance is None or self.confidence is None or self.opinion is None)


class OverrideSet(BaseModel):
    model_config = ConfigDict(extra="allow")

    schema_version: int = 2
    agents: dict[str, AgentOverride] = Field(default_factory=dict)

    def for_agent(self, slug: str) -> AgentOverride:
        return self.agents.get(slug) or AgentOverride()
