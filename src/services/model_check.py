"""The model start check: one real call that proves the model answers.

The check only reports. It never blocks a screen and never stops a feature.
"""

from __future__ import annotations

import logging
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Literal

from ..domain._util import utc_now_iso
from ..errors import AppError, LLMError
from ..llm import prompts

logger = logging.getLogger(__name__)

HealthState = Literal["unknown", "ok", "failed", "demo", "off"]
HealthReason = Literal["", "no_program", "start_failed", "call_failed", "empty_reply"]

_REASON_BY_CODE: dict[str, HealthReason] = {
    "llm_sdk_missing": "start_failed",
    "llm_start_failed": "start_failed",
    "llm_call_failed": "call_failed",
    "llm_empty_reply": "empty_reply",
}


@dataclass(frozen=True)
class ModelHealth:
    """What is known about the model right now."""

    state: HealthState = "unknown"
    reason: HealthReason = ""
    details: str = ""
    checked_at: str = ""


def reason_for(exc: BaseException) -> HealthReason:
    """The health reason of a model error (unknown errors count as a failed call)."""
    code = exc.code if isinstance(exc, AppError) else ""
    return _REASON_BY_CODE.get(code, "call_failed")


def _details_of(exc: BaseException) -> str:
    if isinstance(exc, AppError):
        return exc.details or exc.message_es
    return str(exc)


def _failed(reason: HealthReason, details: str) -> ModelHealth:
    return ModelHealth("failed", reason, details, utc_now_iso())


def check_model(
    runtime_factory: Callable[[], Any],
    which: Callable[[str], str | None] | None = None,
) -> ModelHealth:
    """Look for the program ``opencode``, then make one call. Always closes the runtime."""
    lookup = which if which is not None else shutil.which
    if lookup("opencode") is None:
        return _failed("no_program", "The program 'opencode' was not found on this computer.")
    runtime = None
    try:
        runtime = runtime_factory()
        reply = runtime.one_shot(prompts.HEALTH_CHECK_PROMPT)
    except Exception as exc:  # any failure of the call is a health result, never a crash
        logger.warning("model check failed: %s", exc)
        return _failed(reason_for(exc), _details_of(exc))
    finally:
        if runtime is not None:
            try:
                runtime.close()
            except Exception as exc:  # pragma: no cover - a close error must not hide the result
                logger.warning("model check: closing the runtime failed: %s", exc)
    if not str(reply or "").strip():
        return _failed("empty_reply", "The model returned an empty reply.")
    return ModelHealth("ok", "", "", utc_now_iso())


class HealthMonitor:
    """A thread-safe holder of the model health. The warning follows the last real result."""

    def __init__(self, state: ModelHealth | None = None):
        self._lock = threading.Lock()
        self._health = state or ModelHealth()
        self._runtimes: list[Any] = []
        self._thread: threading.Thread | None = None

    def state(self) -> ModelHealth:
        with self._lock:
            return replace(self._health)

    def _set(self, health: ModelHealth, *, force: bool = False) -> None:
        with self._lock:
            if not force and self._health.state in ("demo", "off"):
                return
            self._health = health

    def reset(self) -> None:
        """Forget the last result (the state goes back to ``unknown``)."""
        self._set(ModelHealth())

    def mark_demo(self) -> None:
        self._set(ModelHealth("demo", checked_at=utc_now_iso()), force=True)

    def record_success(self) -> None:
        self._set(ModelHealth("ok", checked_at=utc_now_iso()))

    def record_failure(self, exc: BaseException) -> None:
        self._set(_failed(reason_for(exc), _details_of(exc)))

    def start_background(
        self,
        runtime_factory: Callable[[], Any],
        which: Callable[[str], str | None] | None = None,
    ) -> threading.Thread:
        """Run ``check_model`` in a daemon thread. The result replaces ``unknown`` only."""

        def tracked_factory() -> Any:
            runtime = runtime_factory()
            with self._lock:
                self._runtimes.append(runtime)
            return runtime

        def work() -> None:
            result = check_model(tracked_factory, which)
            with self._lock:
                if self._health.state == "unknown":  # a real job that finished first wins
                    self._health = result

        thread = threading.Thread(target=work, name="model-check", daemon=True)
        self._thread = thread
        thread.start()
        return thread

    def stop(self, wait_s: float = 1.0) -> None:
        """Close the runtime of the background check and wait briefly for the thread. Never hangs."""
        with self._lock:
            runtimes = list(self._runtimes)
        for runtime in runtimes:
            try:
                runtime.close()
            except Exception as exc:  # best effort at exit
                logger.warning("closing the check runtime failed: %s", exc)
        if self._thread is not None:
            self._thread.join(wait_s)


class _TrackedSession:
    def __init__(self, session: Any, monitor: HealthMonitor):
        self._session = session
        self._monitor = monitor
        self._aborted = False

    def send(self, text: str) -> str:
        try:
            reply = self._session.send(text)
        except Exception as exc:
            if isinstance(exc, LLMError) and not self._aborted:  # a user abort is not a model failure
                self._monitor.record_failure(exc)
            raise
        self._monitor.record_success()
        return reply

    def abort(self) -> None:
        self._aborted = True
        self._session.abort()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._session, name)


class TrackedRuntime:
    """Wraps a runtime so each real model call updates the health monitor."""

    def __init__(self, runtime: Any, monitor: HealthMonitor):
        self._runtime = runtime
        self._monitor = monitor

    def start(self) -> None:
        self._runtime.start()

    def close(self) -> None:
        self._runtime.close()

    def open_session(self, label: str) -> _TrackedSession:
        return _TrackedSession(self._runtime.open_session(label), self._monitor)

    def one_shot(self, prompt: str) -> str:
        try:
            reply = self._runtime.one_shot(prompt)
        except Exception as exc:
            if isinstance(exc, LLMError):  # cancellations and user aborts are not model failures
                self._monitor.record_failure(exc)
            raise
        self._monitor.record_success()
        return reply

    def __enter__(self) -> TrackedRuntime:
        self.start()
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._runtime, name)
