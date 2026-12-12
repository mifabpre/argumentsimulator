"""The debate engine: a single-threaded, deterministic state machine.

The engine never prints and never reads stdin. It drives the LLM sessions one work item at
a time (``tick``), mutates the ``DebateRecord`` and emits events to an ``EventSink``. The
``EngineRunner`` (another module) owns the worker thread and the moderator commands.

Information isolation is structural: a prompt for an agent is built only from that agent's
own briefing, the other agent of the same discussion, the public facts and the plenary
messages. No other discussion's text ever reaches it.
"""

from __future__ import annotations

import functools
import logging
import queue
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from ..domain._util import utc_now_iso
from ..domain.debate import (
    DebateRecord,
    Discussion,
    Fact,
    Question,
    RedLineFlag,
    RoundInfo,
    Turn,
    Vote,
)
from ..domain.events import Event, EventType
from ..domain.persona import Persona
from ..domain.relations import kind_label
from ..errors import AppError, LLMError
from ..llm import prompts
from ..llm.port import LLMRuntime, LLMSession
from ..storage.debates import DebateStore
from .enforcement import (
    apply_persuasibility,
    enforce_verbosity,
    max_argument_chars,
    max_confidence_delta,
)
from .pairing import PairHistory, PairingAgent, form_pairs
from .protocol import TurnPayload, parse_answer, parse_turn, parse_vote, red_line_flag
from .voting import tally

logger = logging.getLogger(__name__)

PLENARY_ID = "PL"


class EngineCommandError(AppError):
    """A moderator command that cannot be applied (the message is Spanish)."""


class EventSink:
    """Numbers events, persists them (optional) and hands them to the UI through a queue."""

    def __init__(
        self,
        store: DebateStore | None = None,
        situation: str = "",
        debate_id: str = "",
        start_seq: int = 0,
    ):
        self.store = store
        self.situation = situation
        self.debate_id = debate_id
        self.queue: queue.Queue[Event] = queue.Queue()
        self.history: list[Event] = []
        self._seq = start_seq
        self._lock = threading.Lock()
        self.closed = False  # after a forced exit: late events are dropped, never persisted

    @property
    def seq(self) -> int:
        return self._seq

    def emit(self, type_: EventType | str, **data: Any) -> Event:
        with self._lock:
            if self.closed:
                return Event(seq=self._seq, ts=utc_now_iso(), type=EventType(type_), data=data)
            self._seq += 1
            event = Event(seq=self._seq, ts=utc_now_iso(), type=EventType(type_), data=data)
            if self.store is not None:
                self.store.append_event(self.situation, self.debate_id, event)
            self.history.append(event)
        self.queue.put(event)
        return event


@dataclass
class _DiscussionState:
    """Runtime-only bookkeeping of one discussion (the durable part is ``Discussion``)."""

    last_speaker: str | None = None
    failures: dict[str, int] = field(default_factory=dict)
    prompted: set[str] = field(default_factory=set)
    delivered: dict[str, int] = field(default_factory=dict)  # partner turns already shown
    extra_notice: dict[str, int] = field(default_factory=dict)
    partner_silent: set[str] = field(default_factory=set)


def _mutator(method: Callable[..., Any]) -> Callable[..., Any]:
    """Run an engine entry point holding the state lock (re-entrant)."""

    @functools.wraps(method)
    def wrapper(self: DebateEngine, *args: Any, **kwargs: Any) -> Any:
        with self._state_lock:
            self._lock_depth += 1
            try:
                return method(self, *args, **kwargs)
            finally:
                self._lock_depth -= 1

    return wrapper


class DebateEngine:
    def __init__(
        self,
        record: DebateRecord,
        runtime: LLMRuntime,
        sink: EventSink,
        store: DebateStore | None = None,
        retry_delay_s: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.record = record
        self.runtime = runtime
        self.sink = sink
        self.store = store
        self.retry_delay_s = retry_delay_s
        self._sleep = sleep
        self.config = record.config
        self.agents: list[str] = list(record.personas)
        self.sessions: dict[str, LLMSession] = {}
        # Guards the visible state against ``snapshot()`` calls from other threads. Mutating
        # entry points hold it; it is released while waiting for the model (see ``_send``).
        self._state_lock = threading.RLock()
        self._lock_depth = 0
        self._sealed = False  # set by ``force_interrupt``: later writes of the worker are dropped

        self.phase = "new"  # new -> rounds -> plenary -> voting -> done
        self.round_no = 0
        self._round_open = False
        self._rr = 0
        self.history = PairHistory()
        self._waiting_prev: str | None = None
        self._waiting_prev_for_prompt: set[str] = set()
        self._round_start_stances: dict[str, tuple[str, int]] = {}
        self.eff: dict[str, tuple[str, int]] = {}
        self._notes: dict[str, str] = {}
        self._dstate: dict[str, _DiscussionState] = {}

        self.vote_requested = False
        self.close_requested = False
        self.stop_requested = False
        self._plenary_done = False
        self._plenary_queue: list[str] = []
        self._plenary_msgs: list[tuple[str, str]] = []
        self._plenary_speakers: list[str] = []  # slug of each plenary message, same order
        self._plenary_relations_sent: set[tuple[str, str]] = set()  # (holder, speaker)
        self._plenary_cursor: dict[str, int] = {}
        self._plenary_started: set[str] = set()
        self._vote_index = 0

        for slug, briefing in record.briefings.items():
            if briefing.initial_stance is not None and briefing.initial_confidence is not None:
                self.eff[slug] = (briefing.initial_stance, briefing.initial_confidence)

    # ------------------------------------------------------------------ queries

    @property
    def finished(self) -> bool:
        return self.phase == "done"

    def persona(self, slug: str) -> Persona:
        return self.record.personas[slug]

    def current_discussions(self) -> list[Discussion]:
        return [d for d in self.record.discussions if d.round == self.round_no]

    def snapshot(self) -> dict[str, Any]:
        """Consistent copy of the visible state (safe to read from another thread)."""
        with self._state_lock:
            return self._snapshot_locked()

    def _snapshot_locked(self) -> dict[str, Any]:
        return {
            "status": self.record.status,
            "phase": self.phase,
            "round": self.round_no,
            "max_rounds": self.config.max_rounds,
            "waiting": self._waiting_prev,
            "discussions": [d.model_dump(mode="json") for d in self.current_discussions()],
            "stances": {slug: list(value) for slug, value in self.eff.items()},
            "outcome": self.record.outcome.label if self.record.outcome else None,
        }

    # ------------------------------------------------------------------ persistence

    def _save(self) -> None:
        if self._sealed:
            return
        self.record.updated_at = utc_now_iso()
        self.record.event_count = self.sink.seq
        if self.store is not None:
            self.store.save(self.record)

    def _emit(self, type_: EventType, **data: Any) -> Event:
        return self.sink.emit(type_, **data)

    # ------------------------------------------------------------------ LLM access

    def _send(self, agent: str, kind: str, text: str) -> str | None:
        """Send one prompt; one retry after ``retry_delay_s`` on a transport error."""
        session = self.sessions[agent]
        for attempt in (1, 2):
            started = time.monotonic()
            try:
                with self._released():
                    reply = session.send(text)
            except LLMError as exc:
                self._log_llm(agent, kind, text, "", str(exc), started)
                if attempt == 1 and not self.stop_requested:
                    self._sleep(self.retry_delay_s)
                    continue
                return None
            self._log_llm(agent, kind, text, reply, "", started)
            return reply
        return None

    @contextmanager
    def _released(self) -> Iterator[None]:
        """Release the state lock while blocked on the model, so snapshots stay responsive."""
        depth = self._lock_depth
        self._lock_depth = 0
        for _ in range(depth):
            self._state_lock.release()
        try:
            yield
        finally:
            for _ in range(depth):
                self._state_lock.acquire()
            self._lock_depth = depth

    def _log_llm(self, agent: str, kind: str, prompt: str, reply: str, error: str, started: float) -> None:
        if self.store is None or self._sealed:
            return
        self.store.append_llm(
            self.record.situation_slug,
            self.record.debate_id,
            {
                "seq": self.sink.seq,
                "agent": agent,
                "kind": kind,
                "prompt": prompt,
                "reply": reply,
                "error": error,
                "duration_ms": int((time.monotonic() - started) * 1000),
            },
        )

    def abort_sessions(self) -> None:
        """Best-effort cancel of in-flight prompts (callable from another thread)."""
        self.stop_requested = True
        for session in list(self.sessions.values()):
            try:
                session.abort()
            except Exception as exc:  # pragma: no cover - depends on the backend
                logger.warning("abort failed: %s", exc)

    # ------------------------------------------------------------------ facts

    def _undelivered_facts(self, agent: str) -> list[str]:
        texts: list[str] = []
        for fact in self.record.facts:
            if agent not in fact.delivered_to:
                fact.delivered_to.append(agent)
                texts.append(fact.text)
        return texts

    def _pop_note(self, agent: str) -> str:
        return self._notes.pop(agent, "")

    # ------------------------------------------------------------------ start

    @_mutator
    def start(self) -> bool:
        """Prime every agent's persistent session. Returns False if the debate could not start."""
        record = self.record
        record.status = "running"
        self._emit(
            EventType.DEBATE_STARTED,
            debate_id=record.debate_id,
            situation=record.situation_slug,
            run_id=record.run_id,
            model=record.model,
            config=self.config.model_dump(mode="json"),
            agents=[
                {
                    "slug": slug,
                    "name": self.persona(slug).name,
                    "archetype": self.persona(slug).archetype,
                    "stance": self.eff.get(slug, ("abstencion", 0))[0],
                    "confidence": self.eff.get(slug, ("abstencion", 0))[1],
                }
                for slug in self.agents
            ],
        )
        self._save()
        for slug in self.agents:
            if self.stop_requested:
                self.interrupt(reason="el moderador salió durante la preparación")
                return False
            persona = self.persona(slug)
            briefing = record.briefings[slug]
            self._emit(EventType.SESSION_PRIMING_STARTED, agent=slug)
            prompt = prompts.build_priming_prompt(
                persona,
                briefing.opinion,
                self.eff[slug][0],
                self.eff[slug][1],
                record.private.get(slug, "") or "(sin conocimiento privado)",
                record.brief,
                max_argument_chars(persona.verbosity, self.config),
                max_confidence_delta(persona.persuasibility, self.config),
            )
            try:
                self.sessions[slug] = self.runtime.open_session(slug)
            except LLMError as exc:
                return self._fail_start(slug, str(exc))
            reply = self._send(slug, "priming", prompt)
            if reply is None:
                return self._fail_start(slug, "no respondió al preparar la sesión")
            self._emit(EventType.SESSION_READY, agent=slug)
        self.phase = "rounds"
        return True

    def _fail_start(self, agent: str, reason: str) -> bool:
        if self.stop_requested:
            self.interrupt(reason="el moderador salió durante la preparación")
            return False
        self._emit(EventType.SESSION_FAILED, agent=agent, reason=reason)
        self._emit(EventType.ERROR, message=f"No se pudo preparar a {agent}: {reason}")
        self._finish("failed")
        return False

    # ------------------------------------------------------------------ tick

    @_mutator
    def tick(self) -> bool:
        """Perform one work item. Returns False once the debate is over."""
        if self.phase == "done":
            return False
        if self.phase == "new" and not self.start():
            return False
        if self.close_requested:
            self._close()
            return False

        if self.phase == "rounds":
            self._tick_rounds()
        elif self.phase == "plenary":
            self._tick_plenary()
        elif self.phase == "voting":
            self._tick_voting()
        return self.phase != "done"

    # -- rounds

    def _tick_rounds(self) -> None:
        if self._round_open:
            if self.vote_requested:
                self._end_running("vote")
            discussion = self._next_running()
            if discussion is not None:
                self._run_turn(discussion)
            else:
                self._end_round()
            return
        if self.round_no >= self.config.max_rounds or self.vote_requested:
            self._after_rounds()
        else:
            self._begin_round()

    def _begin_round(self) -> None:
        self.round_no += 1
        agents = [
            PairingAgent(
                slug,
                self.eff[slug][0],
                self.eff[slug][1],
                self.persona(slug).assertiveness,
            )
            for slug in self.agents
        ]
        result = form_pairs(agents, self.history, self.round_no)
        self.history.record_round(result.pairs, result.waiting, result.openers)
        info = RoundInfo(round=self.round_no, pairs=result.pairs, waiting=result.waiting)
        self.record.rounds.append(info)
        waited = {self._waiting_prev} if self._waiting_prev else set()
        self._waiting_prev_for_prompt = waited
        self._waiting_prev = result.waiting
        self._emit(
            EventType.ROUND_STARTED,
            round=self.round_no,
            pairs=[list(p) for p in result.pairs],
            waiting=result.waiting,
            openers=result.openers,
        )
        if result.note:
            self._emit(EventType.PAIRING_NOTE, round=self.round_no, note=result.note)
        for number, (pair, opener) in enumerate(zip(result.pairs, result.openers, strict=True), start=1):
            discussion = Discussion(
                discussion_id=f"R{self.round_no}-P{number}",
                round=self.round_no,
                agents=pair,
                opener=opener,
                turn_budget={slug: self.config.min_turns_per_agent for slug in pair},
                turns_done={slug: 0 for slug in pair},
                status="running",
            )
            self.record.discussions.append(discussion)
            self._dstate[discussion.discussion_id] = _DiscussionState()
            self._emit(
                EventType.DISCUSSION_STARTED,
                discussion_id=discussion.discussion_id,
                round=self.round_no,
                agents=list(pair),
                opener=opener,
                budget=self.config.min_turns_per_agent,
            )
        self._round_open = True
        self._round_start_stances = dict(self.eff)
        self._save()

    def _next_running(self) -> Discussion | None:
        running = [d for d in self.current_discussions() if d.status == "running"]
        if not running:
            return None
        discussion = running[self._rr % len(running)]
        self._rr += 1
        return discussion

    def _end_round(self) -> None:
        self._round_open = False
        self._emit(EventType.ROUND_ENDED, round=self.round_no)
        if self.eff == self._round_start_stances:
            self._emit(EventType.STALEMATE_DETECTED, round=self.round_no)
        self._save()

    def _after_rounds(self) -> None:
        if self.config.plenary and not self._plenary_done:
            self._plenary_done = True
            order = sorted(self.agents, key=lambda s: (-self.persona(s).assertiveness, s))
            self._plenary_queue = [s for _ in range(self.config.plenary_turns_per_agent) for s in order]
            self.phase = "plenary"
            self._emit(EventType.PLENARY_STARTED, order=order)
            self._save()
            return
        self._start_voting()

    # -- discussions

    def _end_running(self, reason: str) -> None:
        for discussion in self.current_discussions():
            if discussion.status == "running":
                self._end_discussion(discussion, reason)

    def _end_discussion(self, discussion: Discussion, reason: str) -> None:
        discussion.status = "ended"
        discussion.end_reason = reason  # type: ignore[assignment]
        self._emit(EventType.DISCUSSION_ENDED, discussion_id=discussion.discussion_id, reason=reason)
        self._save()

    def _turns_of(self, discussion_id: str) -> list[Turn]:
        return [t for t in self.record.turns if t.discussion_id == discussion_id]

    def _pick_speaker(self, discussion: Discussion, state: _DiscussionState) -> str:
        first, second = discussion.agents
        if state.last_speaker is None:
            candidate = discussion.opener
        else:
            candidate = second if state.last_speaker == first else first
        other = second if candidate == first else first
        if (
            discussion.turns_done.get(candidate, 0) >= discussion.turn_budget.get(candidate, 0)
            and discussion.turns_done.get(other, 0) < discussion.turn_budget.get(other, 0)
        ):
            return other
        return candidate

    def _run_turn(self, discussion: Discussion) -> None:
        state = self._dstate[discussion.discussion_id]
        speaker = self._pick_speaker(discussion, state)
        partner = discussion.agents[1] if speaker == discussion.agents[0] else discussion.agents[0]
        prompt = self._discussion_prompt(discussion, state, speaker, partner)
        turn = self._exchange(speaker, prompt, "discussion", discussion.discussion_id, discussion.round)
        state.last_speaker = speaker
        if turn is None:
            state.failures[speaker] = state.failures.get(speaker, 0) + 1
            state.partner_silent.add(partner)
            if state.failures[speaker] >= self.config.max_consecutive_failures:
                self._end_discussion(discussion, "error")
            return
        state.failures[speaker] = 0
        discussion.turns_done[speaker] = discussion.turns_done.get(speaker, 0) + 1
        self._check_end(discussion)
        self._save()

    def _check_end(self, discussion: Discussion) -> None:
        turns = self._turns_of(discussion.discussion_id)
        if (
            len(turns) >= 2
            and turns[-1].agent != turns[-2].agent
            and turns[-1].wants_to_end
            and turns[-2].wants_to_end
            and all(
                discussion.turns_done.get(slug, 0) >= self.config.min_turns_before_early_end
                for slug in discussion.agents
            )
        ):
            self._end_discussion(discussion, "agreement")
        elif all(
            discussion.turns_done.get(slug, 0) >= discussion.turn_budget.get(slug, 0)
            for slug in discussion.agents
        ):
            self._end_discussion(discussion, "min_turns")

    def _discussion_prompt(
        self, discussion: Discussion, state: _DiscussionState, speaker: str, partner: str
    ) -> str:
        partner_persona = self.persona(partner)
        stance, confidence = self.eff[speaker]
        facts = self._undelivered_facts(speaker)
        note = self._pop_note(speaker)
        partner_turns = [t for t in self._turns_of(discussion.discussion_id) if t.agent == partner]
        shown = state.delivered.get(speaker, 0)
        # Every partner turn since this agent last spoke (the partner may have spoken twice).
        unseen = [(t.argument, t.reaction, t.wants_to_end) for t in partner_turns[shown:]]
        state.delivered[speaker] = len(partner_turns)
        turn_no = discussion.turns_done.get(speaker, 0) + 1
        silent = speaker in state.partner_silent
        state.partner_silent.discard(speaker)
        minimum = discussion.turn_budget.get(speaker, self.config.min_turns_per_agent)

        if speaker not in state.prompted:
            state.prompted.add(speaker)
            return prompts.build_first_turn_prompt(
                round_no=discussion.round,
                partner_name=partner_persona.name,
                partner_archetype=partner_persona.archetype,
                turn_no=turn_no,
                min_turns=minimum,
                stance=stance,
                confidence=confidence,
                facts=facts,
                waited=speaker in self._waiting_prev_for_prompt,
                partner_turns=unseen,
                note=note,
                relation=self._relation_for(speaker, partner),
            )
        return prompts.build_next_turn_prompt(
            partner_name=partner_persona.name,
            turn_no=turn_no,
            min_turns=minimum,
            stance=stance,
            confidence=confidence,
            facts=facts,
            partner_turns=unseen,
            note=note,
            extra_turns=state.extra_notice.pop(speaker, 0),
            partner_silent=silent,
        )

    def _relation_for(self, holder: str, partner: str) -> tuple[str, str] | None:
        """What ``holder`` feels about ``partner`` as ``(kind_es, note)``, or ``None``.

        Only the holder's own relation about a partner it is meeting right now: never the
        relation the partner holds, and never one about a third agent.
        """
        relation = self.record.relations.between(holder, partner)
        if relation is None:
            return None
        return kind_label(relation.kind), relation.note

    # ------------------------------------------------------------------ one turn

    def _exchange(
        self, agent: str, prompt: str, kind: str, discussion_id: str, round_no: int
    ) -> Turn | None:
        """Run one turn of ``agent``: send, parse, enforce, record. ``None`` when it failed."""
        persona = self.persona(agent)
        started_at = utc_now_iso()
        index = len(self._turns_of(discussion_id)) + 1
        self._emit(
            EventType.TURN_STARTED, agent=agent, discussion_id=discussion_id, round=round_no, kind=kind
        )

        reply = self._send(agent, "turn", prompt)
        payload = parse_turn(reply) if reply is not None else None
        if payload is None and reply is not None:
            reply = self._send(agent, "corrective", prompts.CORRECTIVE_TURN)
            payload = parse_turn(reply) if reply is not None else None
        if payload is None:
            self._emit(
                EventType.TURN_FAILED,
                agent=agent,
                discussion_id=discussion_id,
                reason="respuesta ausente o sin el JSON del protocolo",
            )
            return None

        limit = max_argument_chars(persona.verbosity, self.config)
        retry_used = False
        truncated = False
        if len(payload.argument) > limit:
            retry_used = True
            shorter = self._send(agent, "shorten", prompts.build_shorten_prompt(len(payload.argument), limit))
            second = parse_turn(shorter) if shorter is not None else None
            if second is not None:
                payload = second
        argument = payload.argument
        if len(argument) > limit:
            argument, truncated = enforce_verbosity(argument, limit)
            self._emit(EventType.ARGUMENT_TRUNCATED, agent=agent, limit=limit, original=len(payload.argument))

        for warning in payload.warnings:
            self._emit(EventType.PROTOCOL_WARNING, agent=agent, message=warning)

        prev_stance, prev_conf = self.eff[agent]
        raw_stance = payload.stance or prev_stance
        raw_conf = payload.confidence if payload.confidence is not None else prev_conf
        stance, confidence, capped = apply_persuasibility(
            prev_stance, prev_conf, raw_stance, raw_conf, persona.persuasibility, self.config
        )
        flags = self._red_line_flags(agent, payload)

        turn = Turn(
            turn_id=f"{discussion_id}-t{index:02d}",
            discussion_id=discussion_id,
            round=round_no,
            agent=agent,
            index_in_discussion=index,
            kind=kind,  # type: ignore[arg-type]
            argument=argument,
            reaction=payload.reaction,
            wants_to_end=payload.wants_to_end,
            red_line_flags=flags,
            raw_stance=raw_stance,
            raw_confidence=raw_conf,
            stance=stance,
            confidence=confidence,
            capped=capped,
            truncated=truncated,
            retry_used=retry_used,
            started_at=started_at,
            finished_at=utc_now_iso(),
        )
        self.record.turns.append(turn)
        self.eff[agent] = (stance, confidence)
        notes = []
        if capped:
            notes.append(
                f"tu último movimiento fue limitado por tu persuasibilidad (pediste {raw_stance} {raw_conf})"
            )
        if truncated:
            notes.append("tu último argumento fue recortado por superar el máximo de caracteres")
        if notes:
            self._notes[agent] = "; ".join(notes)

        self._emit(EventType.TURN_FINISHED, turn=turn.model_dump(mode="json"))
        if capped:
            self._emit(
                EventType.CONFIDENCE_CAPPED,
                agent=agent,
                raw_stance=raw_stance,
                raw_confidence=raw_conf,
                stance=stance,
                confidence=confidence,
            )
        if stance != prev_stance:
            self._emit(
                EventType.STANCE_CHANGED,
                agent=agent,
                from_stance=prev_stance,
                from_confidence=prev_conf,
                to_stance=stance,
                to_confidence=confidence,
            )
        for flag in flags:
            self._emit(EventType.RED_LINE_FLAGGED, agent=agent, turn_id=turn.turn_id, flag=flag.model_dump())
        if payload.wants_to_end:
            self._emit(EventType.END_REQUESTED, agent=agent, discussion_id=discussion_id)
        self._save()
        return turn

    def _red_line_flags(self, agent: str, payload: TurnPayload) -> list[RedLineFlag]:
        flag, warning = red_line_flag(self.persona(agent), payload.red_line)
        if warning is not None:
            self._emit(EventType.PROTOCOL_WARNING, agent=agent, message=warning)
        return [flag] if flag is not None else []

    # ------------------------------------------------------------------ plenary

    def _tick_plenary(self) -> None:
        if not self._plenary_queue:
            self._emit(EventType.PLENARY_ENDED)
            self._start_voting()
            return
        agent = self._plenary_queue.pop(0)
        stance, confidence = self.eff[agent]
        cursor = self._plenary_cursor.get(agent, 0)
        prompt = prompts.build_plenary_prompt(
            self._plenary_msgs[cursor:],
            stance,
            confidence,
            self._undelivered_facts(agent),
            first=agent not in self._plenary_started,
            note=self._pop_note(agent),
            relations=self._plenary_relations(agent, self._plenary_speakers[cursor:]),
        )
        self._plenary_started.add(agent)
        turn = self._exchange(agent, prompt, "plenary", PLENARY_ID, self.round_no)
        if turn is not None:
            self._plenary_msgs.append((self.persona(agent).name, turn.argument))
            self._plenary_speakers.append(agent)
        self._plenary_cursor[agent] = len(self._plenary_msgs)
        self._save()

    def _plenary_relations(self, holder: str, speakers: list[str]) -> list[tuple[str, str, str]]:
        """``holder``'s own relations about the speakers it hears now, each sent only once."""
        found: list[tuple[str, str, str]] = []
        for speaker in speakers:
            key = (holder, speaker)
            if key in self._plenary_relations_sent:
                continue
            self._plenary_relations_sent.add(key)
            relation = self.record.relations.between(holder, speaker)
            if relation is not None:
                found.append((self.persona(speaker).name, kind_label(relation.kind), relation.note))
        return found

    # ------------------------------------------------------------------ voting

    def _start_voting(self) -> None:
        self.phase = "voting"
        self.record.status = "voting"
        self._vote_index = 0
        self._emit(EventType.VOTE_STARTED)
        self._save()

    def _tick_voting(self) -> None:
        if self._vote_index >= len(self.agents):
            self._finish_vote()
            return
        agent = self.agents[self._vote_index]
        self._vote_index += 1
        prompt = prompts.build_vote_prompt(self._undelivered_facts(agent))
        reply = self._send(agent, "vote", prompt)
        payload = parse_vote(reply) if reply is not None else None
        if payload is None and reply is not None:
            reply = self._send(agent, "corrective", prompts.CORRECTIVE_VOTE)
            payload = parse_vote(reply) if reply is not None else None
        if payload is None:
            vote = Vote(agent=agent, status="failed")
            self.record.votes.append(vote)
            self._emit(EventType.VOTE_FAILED, vote=vote.model_dump(mode="json"))
        else:
            vote = Vote(
                agent=agent,
                status="ok",
                choice=payload.choice,  # type: ignore[arg-type]
                confidence=payload.confidence,
                note=payload.note,
            )
            self.record.votes.append(vote)
            self._emit(EventType.VOTE_CAST, vote=vote.model_dump(mode="json"))
        self._save()

    def _finish_vote(self) -> None:
        outcome = tally(self.record.votes, len(self.agents))
        self.record.outcome = outcome
        self._emit(EventType.OUTCOME_DECIDED, outcome=outcome.model_dump(mode="json"))
        self._finish("completed")

    # ------------------------------------------------------------------ finishing

    def _close(self) -> None:
        self._end_running("close")
        self.record.outcome = tally([], len(self.agents), closed=True)
        self._emit(EventType.DEBATE_CLOSED)
        self._emit(EventType.OUTCOME_DECIDED, outcome=self.record.outcome.model_dump(mode="json"))
        self._finish("closed")

    @_mutator
    def interrupt(self, failed: bool = False, reason: str = "") -> None:
        """End the debate as ``interrupted`` (or ``failed``) keeping everything recorded so far."""
        if self.phase == "done":
            return
        self._end_running("interrupted")
        if failed:
            self._emit(EventType.ERROR, message=reason or "error inesperado")
        else:
            self._emit(EventType.DEBATE_INTERRUPTED, reason=reason)
        self._finish("failed" if failed else "interrupted")

    def force_interrupt(self, reason: str = "") -> None:
        """Save the debate as interrupted from another thread and drop the worker's late writes.

        Takes the state lock (free while the worker waits for the model), so the saved record is
        consistent; afterwards nothing the worker does can touch the files again.
        """
        self.stop_requested = True
        with self._state_lock:
            self.interrupt(reason=reason)
            self._sealed = True
            self.sink.closed = True

    def _finish(self, status: str) -> None:
        if self._sealed:
            return
        self.record.status = status  # type: ignore[assignment]
        self.record.finished_at = utc_now_iso()
        self.phase = "done"
        if status == "completed":
            self._emit(EventType.DEBATE_COMPLETED)
        self._save()
        path = ""
        if self.store is not None:
            path = str(self.store.layout.debate_file(self.record.situation_slug, self.record.debate_id))
        self._emit(EventType.SAVED, path=path, status=status)
        self._save()

    @_mutator
    def set_paused(self, paused: bool) -> None:
        if self.phase == "done":
            return
        self.record.status = "paused" if paused else ("voting" if self.phase == "voting" else "running")
        self._save()

    # ------------------------------------------------------------------ moderator actions

    def _require_open(self) -> None:
        if self.phase == "done":
            raise EngineCommandError("El debate ya terminó.")

    @_mutator
    def inject_fact(self, text: str) -> Fact:
        """The only public channel: every agent receives it at its next prompt."""
        self._require_open()
        text = text.strip()
        if not text:
            raise EngineCommandError("El hecho no puede estar vacío.")
        fact = Fact(fact_id=f"F{len(self.record.facts) + 1}", text=text, injected_at=utc_now_iso())
        self.record.facts.append(fact)
        self._emit(EventType.FACT_INJECTED, fact=fact.model_dump(mode="json"))
        self._save()
        return fact

    @_mutator
    def ask(self, agent: str, text: str) -> Question:
        """Private question: only the asked agent sees it; it is not a turn and moves no stance."""
        self._require_open()
        if agent not in self.agents or agent not in self.sessions:
            raise EngineCommandError(
                f"Agente desconocido '{agent}'. Conocidos: {', '.join(self.agents)}."
            )
        text = text.strip()
        if not text:
            raise EngineCommandError("La pregunta no puede estar vacía.")
        question = Question(
            question_id=f"Q{len(self.record.questions) + 1}", agent=agent, text=text, asked_at=utc_now_iso()
        )
        self._emit(EventType.QUESTION_ASKED, agent=agent, question_id=question.question_id, text=text)
        reply = self._send(agent, "ask", prompts.build_ask_prompt(text, self._undelivered_facts(agent)))
        answer = parse_answer(reply) if reply is not None else None
        if answer is None and reply is not None:
            reply = self._send(agent, "corrective", prompts.CORRECTIVE_ANSWER)
            answer = parse_answer(reply) if reply is not None else None
        question.answered_at = utc_now_iso()
        if answer is None:
            question.status = "failed"
            self.record.questions.append(question)
            self._emit(EventType.QUESTION_FAILED, question=question.model_dump(mode="json"))
        else:
            question.answer = answer
            self.record.questions.append(question)
            self._emit(EventType.QUESTION_ANSWERED, question=question.model_dump(mode="json"))
        self._save()
        return question

    def _find_discussion(self, pair: str) -> Discussion:
        token = pair.strip().upper()
        if token.isdigit():
            token = f"R{self.round_no}-P{int(token)}"
        for discussion in self.record.discussions:
            if discussion.discussion_id.upper() == token:
                return discussion
        raise EngineCommandError(f"No existe la pareja '{pair}' (usa su número en la ronda actual).")

    @_mutator
    def grant_extra_turns(self, pair: str, turns: int = 2) -> Discussion:
        """Add ``turns`` per agent; reopen an ended discussion of the CURRENT round."""
        self._require_open()
        if turns < 1:
            raise EngineCommandError("El número de turnos extra debe ser al menos 1.")
        if self.phase != "rounds":
            raise EngineCommandError("Ya no hay discusiones privadas: el debate pasó al pleno o a la votación.")
        discussion = self._find_discussion(pair)
        if discussion.round != self.round_no:
            raise EngineCommandError("Solo se pueden dar turnos extra en las discusiones de la ronda actual.")
        if discussion.status == "ended" and discussion.end_reason not in ("min_turns", "agreement"):
            raise EngineCommandError(
                f"La discusión {discussion.discussion_id} terminó por '{discussion.end_reason}' y no se reabre."
            )
        state = self._dstate[discussion.discussion_id]
        for slug in discussion.agents:
            discussion.turn_budget[slug] = discussion.turn_budget.get(slug, 0) + turns
            state.extra_notice[slug] = state.extra_notice.get(slug, 0) + turns
        self._emit(EventType.EXTRA_TURNS_GRANTED, discussion_id=discussion.discussion_id, turns=turns)
        if discussion.status == "ended":
            discussion.status = "running"
            discussion.end_reason = None
            self._round_open = True
            self._emit(EventType.DISCUSSION_REOPENED, discussion_id=discussion.discussion_id)
        self._save()
        return discussion

    def request_vote(self) -> None:
        self._require_open()
        self.vote_requested = True

    def request_close(self) -> None:
        self._require_open()
        self.close_requested = True
