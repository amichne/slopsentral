"""The caller gives the time, so the same input always has the same result."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Window:
    started_at: float
    length: float


@dataclass(frozen=True, slots=True)
class Open:
    remaining: float


@dataclass(frozen=True, slots=True)
class Closed:
    since: float


type Admission = Open | Closed


def admit(window: Window, now: float) -> Admission:
    end = window.started_at + window.length
    return Open(end - now) if now < end else Closed(now - end)
