"""Only this module can name the classes behind `Limit` and `Millis`, so only it can build them."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class _Limit:
    value: int


@dataclass(frozen=True, slots=True)
class _Millis:
    value: int


type Limit = _Limit
type Millis = _Millis

ZERO: Millis = _Millis(0)


@dataclass(frozen=True, slots=True)
class Accepted:
    limit: Limit


@dataclass(frozen=True, slots=True)
class Rejected:
    pass


type Parsed = Accepted | Rejected


def parse(raw: int) -> Parsed:
    return Accepted(_Limit(raw)) if raw > 0 else Rejected()


def take(limit: Limit) -> int:
    return limit.value
