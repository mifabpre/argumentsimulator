"""Situation templates: list the built-in ones and create a situation from one."""

from __future__ import annotations

from ..domain.situation import Situation
from ..domain.template import SituationTemplate
from ..storage.paths import DataLayout
from ..storage.templates import TemplateStore
from . import situations as situation_service


def list_templates(layout: DataLayout | None = None) -> tuple[list[SituationTemplate], list[str]]:
    """Built-in templates and warnings for skipped files. ``layout`` is unused (package data)."""
    return TemplateStore().list_templates()


def get_template(slug: str) -> SituationTemplate:
    return TemplateStore().get(slug)


def create_from_template(
    template_slug: str,
    title: str,
    agents: list[str],
    overwrite: bool = False,
    layout: DataLayout | None = None,
    allow_empty: bool = False,
) -> Situation:
    """Create a normal situation through ``situations.create``; the role assignment is not stored."""
    template = TemplateStore().get(template_slug)
    return situation_service.create(
        title,
        agents,
        brief=template.brief_skeleton,
        overwrite=overwrite,
        layout=layout,
        debate_defaults=template.debate_config(),
        template=template.slug,
        allow_empty=allow_empty,
    )


__all__ = ["create_from_template", "get_template", "list_templates"]
