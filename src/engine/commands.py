"""Moderator commands sent to the runner."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Pause:
    pass


@dataclass(frozen=True)
class Resume:
    pass


@dataclass(frozen=True)
class Step:
    pass


@dataclass(frozen=True)
class More:
    pair: str
    turns: int = 2


@dataclass(frozen=True)
class Fact:
    text: str


@dataclass(frozen=True)
class Ask:
    agent: str
    text: str


@dataclass(frozen=True)
class Vote:
    pass


@dataclass(frozen=True)
class Close:
    pass


@dataclass(frozen=True)
class Quit:
    pass


Command = Pause | Resume | Step | More | Fact | Ask | Vote | Close | Quit
