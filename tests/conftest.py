"""Shared fixtures for the test suite.

``data_root`` points the whole application at a temp directory, so no test
ever reads or writes the user's ``cast/``, ``situations/`` or ``debates/``.
``no_network`` (autouse) makes any accidental network access fail loudly.
"""

from __future__ import annotations

import ipaddress
import shutil
import socket
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from src import config as app_config
from src.llm.fake import FakeRuntime
from src.logging_setup import reset_logging

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"

_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """Absolute path of the repository root."""
    return REPO_ROOT


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture
def persona_payload() -> Callable[..., dict[str, Any]]:
    """Build a minimal persona payload exactly as the model layer receives it."""

    def build(**overrides: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "slug": "elena-marchetti",
            "name": "Elena Marchetti",
            "archetype": "pragmatic operator",
        }
        payload.update(overrides)
        return payload

    return build


@pytest.fixture
def data_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temp data root wired in through ARGSIM_HOME, with the standard folders."""
    root = tmp_path / "data"
    for name in ("cast", "situations", "debates"):
        (root / name).mkdir(parents=True)
    monkeypatch.setenv("ARGSIM_HOME", str(root))
    return root


@pytest.fixture
def fake_runtime() -> Callable[..., FakeRuntime]:
    """Factory for ``FakeRuntime`` instances."""

    def build(script: Any = None, latency: Any = None) -> FakeRuntime:
        return FakeRuntime(script, latency)

    return build


@pytest.fixture(autouse=True)
def _clean_global_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Reset process-wide state around every test and never touch the real data root.

    ``ARGSIM_HOME`` defaults to a throwaway folder; the ``data_root`` fixture overrides it.
    """
    monkeypatch.setenv("ARGSIM_HOME", str(tmp_path / "autodata"))
    # No test may open a real editor: multiline input uses the ``.fin`` block unless a test sets one.
    monkeypatch.setenv("ARGSIM_EDITOR", "none")
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.delenv("EDITOR", raising=False)
    app_config.set_cli_overrides(None)
    yield
    app_config.set_cli_overrides(None)
    reset_logging()


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any non-loopback socket connect and any real opencode client."""
    real_connect = socket.socket.connect

    def guarded_connect(self: socket.socket, address: Any) -> Any:
        host = address[0] if isinstance(address, tuple) else None
        if isinstance(address, tuple) and host not in _LOOPBACK:
            try:
                is_loopback = ipaddress.ip_address(str(host)).is_loopback
            except ValueError:
                is_loopback = False
            if not is_loopback:
                raise AssertionError(f"network access in tests: connect({address!r})")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)

    class _NoNetworkOpencode:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            raise AssertionError("network in tests")

    try:
        import opencode
    except ImportError:
        return
    monkeypatch.setattr(opencode, "Opencode", _NoNetworkOpencode)
    import src.llm.opencode_adapter

    monkeypatch.setattr(src.llm.opencode_adapter, "Opencode", _NoNetworkOpencode)


@pytest.fixture
def real_cast(data_root: Path) -> Path:
    """Copy the 4 real persona files (fixtures) into the temp data root."""
    target = data_root / "cast"
    for source in (FIXTURES / "cast").glob("*.json"):
        shutil.copy(source, target / source.name)
    return target


@pytest.fixture
def make_situation(data_root: Path) -> Callable[..., Path]:
    """Create a situation folder with a brief and private files."""

    def build(name: str = "s", agents: tuple[str, ...] = ("alvaro", "pepe")) -> Path:
        folder = data_root / "situations" / name
        (folder / "private").mkdir(parents=True)
        (folder / "brief.md").write_text("Brief compartido.\n", encoding="utf-8")
        for agent in agents:
            (folder / "private" / f"{agent}.md").write_text(f"Secreto de {agent}.\n", encoding="utf-8")
        return folder

    return build


@pytest.fixture
def make_v2(data_root: Path, real_cast: Path) -> Callable[..., Any]:
    """Create a schema-v2 situation (situation.json, brief, private texts) over the real cast."""
    from src.services import situations as situation_service

    def build(
        name: str = "s",
        agents: tuple[str, ...] = ("alvaro", "pepe"),
        brief: str = "Brief compartido.",
        private: bool = True,
    ) -> Any:
        situation = situation_service.create(name, list(agents), brief=brief)
        if private:
            for agent in agents:
                situation_service.set_private(name, agent, f"Secreto de {agent}.")
        return situation

    return build
