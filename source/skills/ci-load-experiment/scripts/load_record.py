"""The provider-neutral record of the CI load of one repository.

An adapter for a CI provider writes this record. Every analysis reads only the record, so a new
provider needs one adapter and no other change. Times are minutes since `since`.
The record holds no file path, no person and no text of a change.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol, TypeGuard

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

SCHEMA_VERSION = 1


class RecordError(Exception):
    """The record or the provider's answer does not have the required shape."""


class Trigger(StrEnum):
    CHANGE = "CHANGE"
    TRUNK = "TRUNK"


class Result(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    SKIPPED = "SKIPPED"


class PushKind(StrEnum):
    """Why a head replaced the one before it."""

    FIRST = "FIRST"
    CONTENT = "CONTENT"
    CONTENT_AND_BASE = "CONTENT_AND_BASE"
    # The same diff on a newer base, although the older head still merged without a conflict.
    BASE_ONLY = "BASE_ONLY"
    # The same diff on a newer base, after the older head conflicted.
    CONFLICT = "CONFLICT"
    SAME_DIFF = "SAME_DIFF"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class Window:
    since: datetime
    until: datetime

    def minutes(self, moment: datetime) -> float:
        return round((moment - self.since).total_seconds() / 60, 2)

    def days(self) -> tuple[datetime, ...]:
        count = -(-(self.until - self.since) // timedelta(days=1))
        return tuple(self.since + timedelta(days=at) for at in range(count))


@dataclass(frozen=True, slots=True)
class RawChange:
    """One pull request, or what the provider calls one."""

    number: int
    # The repository and branch of the head. Two forks can use one branch name.
    source: str
    base: str
    opened: datetime
    closed: datetime | None
    landed: datetime | None
    landing_commit: str | None


@dataclass(frozen=True, slots=True)
class RawRun:
    identity: str
    workflow: str
    trigger: Trigger
    commit: str
    # Written as the change writes it, so that the two match.
    source: str
    started: datetime
    ended: datetime
    result: Result


class Provider(Protocol):
    """What an adapter supplies. Everything else comes from Git."""

    def trunk(self) -> str: ...
    def clone_url(self) -> str: ...
    def changes(self, window: Window) -> Sequence[RawChange]: ...
    def runs(self, window: Window) -> Sequence[RawRun]: ...
    def jobs(self, run: RawRun) -> Mapping[str, float]:
        """The runner minutes of each job, by its name."""
        ...


@dataclass(frozen=True, slots=True)
class Base:
    """The commit of the default branch that a head stands on."""

    at: float
    # The change that landed as this commit, when the window holds it.
    landing: int | None
    shares_files: bool


@dataclass(frozen=True, slots=True)
class Push:
    at: float
    kind: PushKind
    result: Result
    runner_minutes: float
    wall_minutes: float
    # The newest author time and commit time of the head. A rebase keeps the first and moves the second.
    authored: float
    committed: float
    base: Base | None


@dataclass(frozen=True, slots=True)
class Change:
    number: int
    opened: float
    landed: float | None
    # It stood on the branch of another change when the record was made.
    stacked: bool
    pushes: tuple[Push, ...]


@dataclass(frozen=True, slots=True)
class TrunkRun:
    at: float
    result: Result
    runner_minutes: float
    wall_minutes: float
    # Minutes of jobs that had already passed for the same Git tree in the run of the landed change.
    repeated_minutes: float


@dataclass(frozen=True, slots=True)
class Load:
    provider: str
    repository: str
    since: datetime
    until: datetime
    changes: tuple[Change, ...]
    trunk_runs: tuple[TrunkRun, ...]
    # Pairs that were open together, whose final heads conflict in Git; the older one is first.
    conflicts: tuple[tuple[int, int], ...]


def _push(one: Push) -> dict[str, object]:
    base = (
        None
        if one.base is None
        else {"at": one.base.at, "landing": one.base.landing, "sharesFiles": one.base.shares_files}
    )
    return {
        "at": one.at, "kind": one.kind.value, "result": one.result.value, "runnerMinutes": one.runner_minutes,
        "wallMinutes": one.wall_minutes, "authored": one.authored, "committed": one.committed, "base": base,
    }  # fmt: skip


def write(load: Load) -> str:
    """One change on each line, so that a diff of two records stays readable."""
    head = {
        "schemaVersion": SCHEMA_VERSION, "provider": load.provider, "repository": load.repository,
        "since": load.since.isoformat(), "until": load.until.isoformat(),
    }  # fmt: skip
    changes = [
        {
            "number": one.number,
            "opened": one.opened,
            "landed": one.landed,
            "stacked": one.stacked,
            "pushes": [_push(push) for push in one.pushes],
        }
        for one in load.changes
    ]
    runs = [
        {
            "at": one.at,
            "result": one.result.value,
            "runnerMinutes": one.runner_minutes,
            "wallMinutes": one.wall_minutes,
            "repeatedMinutes": one.repeated_minutes,
        }
        for one in load.trunk_runs
    ]

    def rows(items: Sequence[object]) -> str:
        return (
            "[\n" + ",\n".join(json.dumps(item, separators=(",", ":")) for item in items) + "\n]"
            if items
            else "[]"
        )

    parts = [f"{json.dumps(key)}: {json.dumps(value)}" for key, value in head.items()]
    parts += [
        f'"changes": {rows(changes)}',
        f'"trunkRuns": {rows(runs)}',
        f'"conflicts": {json.dumps([list(pair) for pair in load.conflicts])}',
    ]
    return "{\n" + ",\n".join(parts) + "\n}\n"


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def is_array(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def objects(value: object, where: str) -> list[dict[str, object]]:
    found = [item for item in value if is_object(item)] if is_array(value) else []
    if not is_array(value) or len(found) != len(value):
        msg = f"{where} must be a list of objects"
        raise RecordError(msg)
    return found


def text(fields: dict[str, object], key: str) -> str:
    value = fields.get(key)
    if not isinstance(value, str):
        msg = f"{key} must be a text"
        raise RecordError(msg)
    return value


def whole(value: object, where: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        msg = f"{where} must be a whole number"
        raise RecordError(msg)
    return value


def number(fields: dict[str, object], key: str) -> float:
    value = fields.get(key)
    if not isinstance(value, int | float) or isinstance(value, bool):
        msg = f"{key} must be a number"
        raise RecordError(msg)
    return float(value)


def truth(fields: dict[str, object], key: str) -> bool:
    value = fields.get(key)
    if not isinstance(value, bool):
        msg = f"{key} must be true or false"
        raise RecordError(msg)
    return value


def moment(value: object, where: str) -> datetime:
    try:
        found = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        found = None
    if found is None or found.tzinfo is None:
        msg = f"{where} must be a time with an offset"
        raise RecordError(msg)
    return found.astimezone(UTC)


def _read_base(value: object) -> Base | None:
    if value is None:
        return None
    if not is_object(value):
        msg = "base must be an object or null"
        raise RecordError(msg)
    landing = value.get("landing")
    return Base(
        number(value, "at"),
        None if landing is None else whole(landing, "landing"),
        truth(value, "sharesFiles"),
    )


def _read_push(fields: dict[str, object]) -> Push:
    return Push(
        number(fields, "at"), PushKind(text(fields, "kind")), Result(text(fields, "result")), number(fields, "runnerMinutes"),
        number(fields, "wallMinutes"), number(fields, "authored"), number(fields, "committed"), _read_base(fields.get("base")),
    )  # fmt: skip


def _read_change(fields: dict[str, object]) -> Change:
    pushes = tuple(_read_push(item) for item in objects(fields.get("pushes"), "pushes"))
    if not pushes:
        msg = "a change must have at least one push"
        raise RecordError(msg)
    landed = None if fields.get("landed") is None else number(fields, "landed")
    return Change(
        whole(fields.get("number"), "number"),
        number(fields, "opened"),
        landed,
        truth(fields, "stacked"),
        pushes,
    )


def _read_pair(value: object) -> tuple[int, int]:
    if not is_array(value) or len(value) != len(("older", "newer")):
        msg = "conflicts must be a list of pairs"
        raise RecordError(msg)
    return whole(value[0], "conflicts"), whole(value[1], "conflicts")


def read(content: str) -> Load:
    try:
        fields: object = json.loads(content)
        if not is_object(fields) or fields.get("schemaVersion") != SCHEMA_VERSION:
            msg = f"the record must be an object with schemaVersion {SCHEMA_VERSION}"
            raise RecordError(msg)
        pairs = fields.get("conflicts")
        if not is_array(pairs):
            msg = "conflicts must be a list"
            raise RecordError(msg)
        return Load(
            text(fields, "provider"), text(fields, "repository"), moment(fields.get("since"), "since"), moment(fields.get("until"), "until"),
            tuple(_read_change(item) for item in objects(fields.get("changes"), "changes")),
            tuple(
                TrunkRun(number(item, "at"), Result(text(item, "result")), number(item, "runnerMinutes"), number(item, "wallMinutes"), number(item, "repeatedMinutes"))
                for item in objects(fields.get("trunkRuns"), "trunkRuns")
            ),
            tuple(_read_pair(item) for item in pairs),
        )  # fmt: skip
    except ValueError as error:
        raise RecordError(str(error)) from None
