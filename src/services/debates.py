"""Debate use cases: prepare, start, re-run, list, load for replay and compare."""

from __future__ import annotations

import logging
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from ..config import DEMO_MODEL, load_config
from ..domain._util import utc_now_iso
from ..domain.debate import DebateConfig, DebateRecord
from ..domain.events import Event
from ..domain.relations import RelationSet
from ..engine.compare import DebateComparison, compare_records
from ..engine.engine import DebateEngine, EventSink
from ..engine.replay import ReplayView, view_from_events, view_from_record
from ..engine.runner import EngineRunner
from ..errors import InvalidInput, NotFound
from ..llm.port import LLMRuntime
from ..storage.debates import DebateStore
from ..storage.jsonio import read_json_tolerant
from ..storage.paths import DataLayout, validate_debate_id, validate_slug
from ..storage.runs import RunStore
from ..storage.situations import SituationStore
from ._common import ProgressCallback, resolve_layout
from .briefing import BuildReport, build_briefings, require_ready_for_debate

logger = logging.getLogger(__name__)

MIN_AGENTS = 2


@dataclass
class PreparedDebate:
    """A debate ready to start: the self-contained record plus what the user should know."""

    record: DebateRecord
    unreviewed: list[str] = field(default_factory=list)  # agents whose briefing was never reviewed
    layout: DataLayout | None = None


def prepare_rerun(
    situation_slug: str,
    runtime: LLMRuntime,
    progress: ProgressCallback | None = None,
    layout: DataLayout | None = None,
) -> BuildReport:
    """Explicit re-run: a NEW run from the current personas, with every briefing rebuilt.

    Brief, private texts and overrides are kept (they live on the situation); earlier
    runs and their debates are never touched. All new briefings start unreviewed.
    """
    return build_briefings(
        situation_slug, runtime, progress=progress, agents=None, new_run=True, reason="rerun", layout=layout
    )


rerun = prepare_rerun


def _seed_for(debate_id: str) -> int:
    return zlib.crc32(debate_id.encode("utf-8"))


def prepare_debate(
    situation_slug: str,
    settings: dict[str, object] | None = None,
    model: str | None = None,
    layout: DataLayout | None = None,
) -> PreparedDebate:
    """Build the debate record from the situation's CURRENT run.

    Refuses to start while any briefing is failed or missing, or while the cast changed
    since the run (a re-run is needed). ``settings`` overrides the situation's debate
    defaults (``min_turns_per_agent``, ``max_rounds``, ``plenary``, ``max_parallel_pairs``).
    """
    layout = resolve_layout(layout)
    situations = SituationStore(layout)
    situation = situations.get(validate_slug(situation_slug))
    slug = situation.slug
    brief = situations.read_brief(slug)
    if not brief:
        raise InvalidInput(f"La situación '{slug}' no tiene brief.")
    if len(situation.agents) < MIN_AGENTS:
        raise InvalidInput(f"Un debate necesita al menos {MIN_AGENTS} agentes (la situación '{slug}' tiene {len(situation.agents)}).")

    briefing_set = require_ready_for_debate(slug, layout)
    runs = RunStore(layout)
    run = runs.load_run(slug, briefing_set.run_id)
    removed = [a for a in run.persona_hashes if a not in situation.agents]
    if removed:
        raise InvalidInput(
            f"El cast cambió desde la ejecución actual (retirados: {', '.join(removed)}). "
            f"Re-ejecuta con 'briefing build --situation {slug} --new-run'.",
            code="cast_changed",
            params={"agents": removed, "slug": slug},
        )

    config_data = situation.debate_defaults.model_dump()
    config_data.update({k: v for k, v in (settings or {}).items() if v is not None})
    try:
        config = DebateConfig.model_validate(config_data)
    except ValidationError as exc:
        raise InvalidInput(f"Ajustes de debate no válidos: {exc}") from exc

    store = DebateStore(layout)
    config_now = load_config()
    demo = config_now.demo
    debate_id = store.new_debate_id(slug, demo=demo)
    config = config.model_copy(update={"seed": _seed_for(debate_id)})

    record = DebateRecord(
        debate_id=debate_id,
        situation_slug=slug,
        run_id=briefing_set.run_id,
        status="running",
        created_at=utc_now_iso(),
        updated_at=utc_now_iso(),
        model=DEMO_MODEL if demo else (model or config_now.model),
        demo=demo,
        config=config,
        brief=brief,
        private={agent: situations.read_private(slug, agent) for agent in situation.agents},
        personas={agent: runs.load_snapshot(slug, briefing_set.run_id, agent) for agent in situation.agents},
        briefings={agent: briefing_set.briefings[agent] for agent in situation.agents},
        overrides=situations.load_overrides(slug),
        # The RUN snapshot, not the current file: a later relations edit never reaches this debate.
        relations=runs.load_relations(slug, briefing_set.run_id),
    )
    unreviewed = [a for a in situation.agents if not briefing_set.briefings[a].reviewed]
    return PreparedDebate(record=record, unreviewed=unreviewed, layout=layout)


def start_debate(
    prepared: PreparedDebate,
    runtime: LLMRuntime,
    start_paused: bool = False,
    retry_delay_s: float = 2.0,
) -> EngineRunner:
    """Start the engine in its worker thread and return the runner.

    The caller owns ``runtime`` and must keep it open until the runner has finished.
    Every event is saved to ``<id>.events.jsonl`` and consumed from ``runner.events``.
    """
    layout = prepared.layout or resolve_layout()
    store = DebateStore(layout)
    record = prepared.record
    sink = EventSink(store, record.situation_slug, record.debate_id)
    engine = DebateEngine(record, runtime, sink, store=store, retry_delay_s=retry_delay_s)
    runner = EngineRunner(engine, sink, start_paused=start_paused)
    runner.start()
    return runner


# ----------------------------------------------------------------------------- listing


@dataclass(frozen=True)
class DebateSummary:
    ref: str  # debate-id for v2, file name for legacy
    situation: str
    status_es: str
    outcome: str
    created_at: str
    legacy: bool = False
    demo: bool = False
    counts: dict[str, int] = field(default_factory=dict)  # the vote counts, for "a favor (2 de 3)"
    agent_count: int = 0


_STATUS_LABEL = {
    "running": "interrumpido",  # a record still 'running' on disk means the process died
    "paused": "interrumpido",
    "voting": "interrumpido",
    "interrupted": "interrumpido",
    "completed": "completado",
    "closed": "cerrado",
    "failed": "fallido",
}


def list_debates(situation: str | None = None, layout: DataLayout | None = None) -> list[DebateSummary]:
    """v2 debates (all situations, or one) plus legacy v1 transcripts, oldest first."""
    layout = resolve_layout(layout)
    situations = SituationStore(layout)
    store = DebateStore(layout)
    wanted = validate_slug(situation) if situation else None
    summaries: list[DebateSummary] = []
    for slug in situations.list_slugs():
        if wanted and slug != wanted:
            continue
        for record in store.list_records(slug):
            label = record.outcome.label if record.outcome and record.outcome.label else "sin resultado"
            summaries.append(
                DebateSummary(
                    record.debate_id, slug, _STATUS_LABEL.get(record.status, record.status), label,
                    record.created_at,
                    demo=record.demo or record.model == DEMO_MODEL,
                    counts=dict(record.outcome.counts) if record.outcome else {},
                    agent_count=len(record.personas),
                )
            )
    for path in store.legacy_files():
        legacy = store.load_legacy(path)
        if wanted and legacy.situation_name != wanted:
            continue
        summaries.append(
            DebateSummary(path.name, legacy.situation_name, "formato antiguo", legacy.outcome, legacy.saved_at, True)
        )
    summaries.sort(key=lambda s: (s.created_at, s.ref))
    return summaries


# ----------------------------------------------------------------------------- replay


@dataclass
class ReplayData:
    kind: str  # "v2" or "legacy"
    view: ReplayView | None = None
    events: list[Event] = field(default_factory=list)
    text: str = ""  # legacy transcript
    relations: RelationSet = field(default_factory=RelationSet)  # snapshot stored in the record
    names: dict[str, str] = field(default_factory=dict)  # slug -> display name


def _find_v2(store: DebateStore, situations: SituationStore, ref: str, situation: str | None) -> tuple[str, str] | None:
    try:
        debate_id = validate_debate_id(ref)
    except InvalidInput:
        return None
    candidates = [validate_slug(situation)] if situation else situations.list_slugs()
    for slug in candidates:
        if store.layout.debate_file(slug, debate_id).is_file():
            return slug, debate_id
    return None


def load_for_replay(ref: str, situation: str | None = None, layout: DataLayout | None = None) -> ReplayData:
    """Load a saved debate for replay. Never starts a runtime.

    ``ref`` is a v2 debate id, a legacy file name, or a path inside the data root
    (``debates/`` or ``situations/<slug>/debates/``); anything else is refused without reading it.
    """
    layout = resolve_layout(layout)
    store = DebateStore(layout)
    found = _find_v2(store, SituationStore(layout), ref, situation)
    if found is not None:
        slug, debate_id = found
        return _load_v2(store, slug, debate_id)

    path = store.resolve_replay_path(ref)
    data, warning = read_json_tolerant(path)
    if warning is not None:
        raise InvalidInput(f"El archivo de replay no es una transcripción válida: {warning}")
    if isinstance(data, dict) and data.get("schema_version") == 2:
        return _load_v2(store, path.parent.parent.name, path.stem)
    try:
        legacy = store.load_legacy(path)
    except (ValueError, ValidationError) as exc:
        raise InvalidInput(f"El archivo de replay no es una transcripción válida: {exc}") from exc
    return ReplayData(kind="legacy", text=f"{legacy.transcript_md}\n\n[replay] resultado: {legacy.outcome}")


def _load_v2(store: DebateStore, slug: str, debate_id: str) -> ReplayData:
    try:
        record = store.load(slug, debate_id)
    except NotFound as exc:
        raise InvalidInput(f"El archivo de replay no es una transcripción válida: {exc}") from exc
    events = store.load_events(slug, debate_id)
    view = view_from_events(events) if events else view_from_record(record)
    return ReplayData(
        kind="v2",
        view=view,
        events=events,
        relations=record.relations,
        names={slug: persona.name for slug, persona in record.personas.items()},
    )


def latest_legacy_transcript(situation: str, layout: DataLayout | None = None) -> Path | None:
    return DebateStore(resolve_layout(layout)).find_latest_legacy(situation)


# ----------------------------------------------------------------------------- compare


def _locate_v2(store: DebateStore, situations: SituationStore, ref: str, situation: str | None) -> DebateRecord:
    """The v2 record for ``ref``; legacy refs and refs of another situation are refused."""
    try:
        debate_id = validate_debate_id(ref)
    except InvalidInput:
        raise InvalidInput(
            f"'{ref}' no es un debate del formato nuevo: solo se comparan debates v2 (los antiguos no)."
        ) from None
    owners = [slug for slug in situations.list_slugs() if store.layout.debate_file(slug, debate_id).is_file()]
    if situation is not None and situation not in owners:
        if owners:
            raise InvalidInput(f"El debate '{debate_id}' es de la situación '{owners[0]}', no de '{situation}'.")
        raise InvalidInput(f"No existe el debate '{debate_id}' en la situación '{situation}'.")
    if situation is None:
        if not owners:
            raise InvalidInput(f"No existe el debate '{debate_id}'.")
        situation = owners[0]
    try:
        return store.load(situation, debate_id)
    except NotFound as exc:
        raise InvalidInput(str(exc)) from exc


def compare_debates(
    situation: str | None,
    ref_a: str,
    ref_b: str,
    layout: DataLayout | None = None,
) -> DebateComparison:
    """Compare two different v2 debates of one situation. Read-only: no file, no runtime.

    ``situation=None`` takes it from the debates themselves (they must share it).
    Legacy debates, debates of different situations and the same debate twice raise ``InvalidInput``.
    """
    layout = resolve_layout(layout)
    store = DebateStore(layout)
    situations = SituationStore(layout)
    wanted = validate_slug(situation) if situation else None
    if ref_a == ref_b:
        raise InvalidInput("Elige dos debates distintos: no se puede comparar un debate consigo mismo.")
    left = _locate_v2(store, situations, ref_a, wanted)
    right = _locate_v2(store, situations, ref_b, wanted or left.situation_slug)
    if left.debate_id == right.debate_id:
        raise InvalidInput("Elige dos debates distintos: no se puede comparar un debate consigo mismo.")
    return compare_records(left, right)
