from __future__ import annotations

import dataclasses
import enum
import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

GH_PREFIX = ("gh",)
FAILURE_CONCLUSIONS = {
    "action_required",
    "cancelled",
    "failure",
    "startup_failure",
    "stale",
    "timed_out",
}
INELIGIBLE_DURATION_CONCLUSIONS = {"action_required", "cancelled", "startup_failure"}
STATE_VERSION = 1


class ObserverError(Exception):
    pass


class TransientObserverError(ObserverError):
    pass


class TargetKind(str, enum.Enum):
    RUN = "RUN"
    PR = "PR"


class WaitPredicate(str, enum.Enum):
    STATUS_CHANGE = "status-change"
    TERMINAL = "terminal"


class Outcome(str, enum.Enum):
    PENDING = "pending"
    SUCCESS = "success"
    FAILURE = "failure"
    TIMEOUT = "timeout"
    ERROR = "error"


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


class CommandRunner(Protocol):
    def __call__(self, args: Sequence[str], cwd: Path, /) -> CommandResult: ...


@dataclass(frozen=True)
class Origin:
    """The host and `OWNER/REPO` that the origin remote names."""

    host: str
    slug: str


@dataclass(frozen=True)
class Commit:
    value: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[0-9a-f]{40}", self.value):
            msg = "head SHA must be a full lowercase 40-character commit SHA"
            raise ObserverError(msg)


@dataclass(frozen=True)
class Target:
    kind: TargetKind
    value: str
    required: bool = False
    head: Commit | None = None

    def __post_init__(self) -> None:
        if self.kind == TargetKind.RUN and self.required:
            msg = "required checks apply to PR targets only"
            raise ObserverError(msg)


@dataclass(frozen=True)
class Snapshot:
    target: Target
    outcome: Outcome
    status: str
    conclusion: str
    summary: str
    details: dict[str, Any]

    @property
    def state_key(self) -> str:
        target = dataclasses.asdict(self.target)
        if self.target.head is None:
            del target["head"]
        payload = {
            "target": target,
            "status": self.status,
            "conclusion": self.conclusion,
            "details": self.details,
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True)
class TimeoutRecommendation:
    seconds: int
    source: str
    sample_count: int
    p50_seconds: int | None
    p95_seconds: int | None
    maximum_seconds: int | None


@dataclass(frozen=True)
class ActiveRequest:
    target: Target
    predicate: WaitPredicate
    baseline: Snapshot
    timeout: TimeoutRecommendation
    armed_at: str
    expires_at: str

    def __post_init__(self) -> None:
        if self.target != self.baseline.target:
            msg = "active target does not match its baseline"
            raise ObserverError(msg)
        if self.target.kind == TargetKind.PR and self.target.head is None:
            msg = "active PR observation needs a bound head SHA; arm it again"
            raise ObserverError(msg)


@dataclass(frozen=True)
class DurationSample:
    repository: str
    workflow: str
    event: str
    run_id: str
    attempt: int
    conclusion: str
    run_started_at: str
    updated_at: str
    duration_seconds: int
    observed_at: str


class WakeSource(str, enum.Enum):
    """What ended each pause between two reads of the remote state."""

    NONE = "none"  # the first read already satisfied the predicate
    EVENTS = "events"  # a pull request event, or the bounded quiet listen
    POLLING = "polling"  # a timed sleep


class PollingReason(str, enum.Enum):
    """Why a wait slept on a timer instead of listening for events."""

    RUN_TARGET = "run-target"  # events exist for pull requests only
    OTHER_HOST = "other-host"  # events exist on github.com only
    ORIGIN_UNRESOLVED = "origin-unresolved"  # the origin remote names no repository
    LISTENER_REFUSED = "listener-refused"  # `gh event listen` exited with an error


@dataclass(frozen=True)
class WakeReport:
    source: WakeSource
    events: int
    reason: PollingReason | None = None
    detail: str = ""


@dataclass(frozen=True)
class WaitResult:
    target: Target
    predicate: WaitPredicate
    outcome: Outcome
    previous: Snapshot
    current: Snapshot
    polls: int
    started_at: str
    finished_at: str
    timeout: TimeoutRecommendation
    failure_logs: list[dict[str, Any]]
    error: str | None = None
    wake: WakeReport = WakeReport(WakeSource.NONE, events=0)
