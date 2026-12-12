"""The worker thread that runs a ``DebateEngine`` and applies moderator commands.

One thread owns the engine and every LLM session; the UI runs in the caller's thread and
talks to the runner through ``send`` and the event queue. ``pause`` and ``quit`` are
announced immediately from the caller's thread (``pause_requested``; sessions aborted) and
take effect when the in-flight LLM call returns.
"""

from __future__ import annotations

import logging
import queue
import threading
from typing import Any

from ..domain.events import Event, EventType
from ..errors import AppError
from .commands import Ask, Close, Command, Fact, More, Pause, Quit, Resume, Step, Vote
from .engine import DebateEngine, EngineCommandError, EventSink

logger = logging.getLogger(__name__)

_POLL_S = 0.05


class EngineRunner:
    def __init__(
        self,
        engine: DebateEngine,
        sink: EventSink | None = None,
        start_paused: bool = False,
    ):
        self.engine = engine
        self.sink = sink or engine.sink
        self.events: queue.Queue[Event] = self.sink.queue
        self._commands: queue.Queue[Command] = queue.Queue()
        self._thread = threading.Thread(target=self._work, name="debate-engine", daemon=True)
        self._pause_pending = threading.Event()
        self._paused = threading.Event()
        self._quit = threading.Event()
        self._start_paused = start_paused
        self.error: BaseException | None = None

    # ------------------------------------------------------------------ public API

    def start(self) -> None:
        self._thread.start()

    def send(self, command: Command) -> None:
        """Queue a command. ``Pause`` and ``Quit`` are announced right away."""
        if isinstance(command, Pause):
            if not self._paused.is_set() and not self._pause_pending.is_set():
                self._pause_pending.set()
                self.sink.emit(EventType.PAUSE_REQUESTED)
            return
        if isinstance(command, Quit):
            self._quit.set()
            self.engine.abort_sessions()
        self._commands.put(command)

    def force_stop(self, reason: str = "salida forzada por el moderador") -> None:
        """Give up on a worker stuck in a model call: save as interrupted and drop its late writes."""
        self._quit.set()
        self.engine.abort_sessions()
        self.engine.force_interrupt(reason)

    def join(self, timeout: float | None = None) -> bool:
        """Wait for the worker; True when it has finished."""
        self._thread.join(timeout)
        return not self._thread.is_alive()

    @property
    def alive(self) -> bool:
        return self._thread.is_alive()

    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    def state_snapshot(self) -> dict[str, Any]:
        snapshot = self.engine.snapshot()
        snapshot["paused"] = self._paused.is_set()
        snapshot["pause_pending"] = self._pause_pending.is_set()
        return snapshot

    # ------------------------------------------------------------------ worker

    def _work(self) -> None:
        engine = self.engine
        try:
            if self._start_paused:
                self._pause_pending.set()
            if not engine.start():
                return
            while not engine.finished:
                self._drain_commands()
                if self._quit.is_set():
                    engine.interrupt(reason="el moderador salió")
                    break
                if self._pause_pending.is_set() and not self._paused.is_set():
                    self._enter_pause()
                if self._paused.is_set():
                    self._wait_while_paused()
                    continue
                engine.tick()
        except BaseException as exc:  # the record must survive any failure of the worker
            self.error = exc
            logger.exception("debate worker crashed")
            try:
                if isinstance(exc, KeyboardInterrupt):
                    engine.interrupt(reason="interrumpido")
                else:
                    engine.interrupt(failed=True, reason=f"{type(exc).__name__}: {exc}")
            except Exception:  # pragma: no cover - last resort
                logger.exception("could not save the interrupted debate")
        finally:
            if not engine.finished:
                engine.interrupt(reason="el trabajador terminó")

    def _enter_pause(self) -> None:
        self._paused.set()
        self._pause_pending.clear()
        self.engine.set_paused(True)
        self.sink.emit(EventType.PAUSED, round=self.engine.round_no)

    def _leave_pause(self) -> None:
        self._paused.clear()
        self._pause_pending.clear()
        self.engine.set_paused(False)
        self.sink.emit(EventType.RESUMED)

    def _wait_while_paused(self) -> None:
        """Block (polling) until a command arrives; ``Step`` runs exactly one work item."""
        try:
            command = self._commands.get(timeout=_POLL_S)
        except queue.Empty:
            return
        self._apply(command)

    def _drain_commands(self) -> None:
        while True:
            try:
                command = self._commands.get_nowait()
            except queue.Empty:
                return
            self._apply(command)

    def _apply(self, command: Command) -> None:
        engine = self.engine
        try:
            if isinstance(command, Resume):
                if self._paused.is_set():
                    self._leave_pause()
                elif self._pause_pending.is_set():
                    self._pause_pending.clear()
                    self.sink.emit(EventType.RESUMED)
            elif isinstance(command, Step):
                if not self._paused.is_set():
                    self.sink.emit(EventType.ERROR, message="step solo funciona con el debate en pausa.")
                    return
                engine.tick()
                self.sink.emit(EventType.STEP_DONE)
            elif isinstance(command, Fact):
                engine.inject_fact(command.text)
            elif isinstance(command, Ask):
                engine.ask(command.agent, command.text)
            elif isinstance(command, More):
                engine.grant_extra_turns(command.pair, command.turns)
            elif isinstance(command, Vote):
                engine.request_vote()
            elif isinstance(command, Close):
                engine.request_close()
            elif isinstance(command, Quit):
                self._quit.set()
        except (EngineCommandError, AppError) as exc:
            self.sink.emit(EventType.ERROR, message=exc.message_es)
