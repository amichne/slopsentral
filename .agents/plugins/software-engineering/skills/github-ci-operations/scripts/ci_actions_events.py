"""Wake a pending observation on GitHub pull request events instead of a timer.

GitHub Event Streams delivers pull request events through `gh event listen`
(GitHub CLI 2.105.0 or later). The preview covers pull requests on github.com
for enabled accounts. An event says that something changed, not what changed, so
each wake-up is only a reason to read the checks again: the observer's predicate
and head binding stay the single source of the result. Where the listener cannot
be used, the wait sleeps on its timer exactly as before.
"""

from __future__ import annotations

import enum
import re
import subprocess
from typing import TYPE_CHECKING, Protocol

from ci_actions_process import pr_number, resolve_origin
from ci_actions_types import (
    GH_PREFIX,
    CommandResult,
    CommandRunner,
    ObserverError,
    PollingReason,
    Target,
    TargetKind,
    WakeReport,
    WakeSource,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

# A check suite completing or the head moving can change the observed checks.
PULL_REQUEST_EVENT_TYPES = (
    "com.github.pull_request.check_suite.status.changed.v1",
    "com.github.pull_request.head.changed.v1",
)
EVENT_STREAM_HOST = "github.com"
LISTEN_TIMEOUT_EXIT = 8  # `gh event listen --timeout` reached its bound without an event
# Streams do not replay, and commit statuses send no event: read at least this often.
QUIET_READ_SECONDS = 300
LISTEN_GRACE_SECONDS = 30
DETAIL_LIMIT = 200


class Listener(Protocol):
    def __call__(
        self, args: Sequence[str], cwd: Path, timeout_seconds: float, /
    ) -> CommandResult: ...


def run_listener(args: Sequence[str], cwd: Path, timeout_seconds: float) -> CommandResult:
    try:
        process = subprocess.run(
            args, check=False, cwd=cwd, text=True, capture_output=True, timeout=timeout_seconds
        )
    except subprocess.TimeoutExpired:
        return CommandResult(LISTEN_TIMEOUT_EXIT, "", "listener outlived its bound")
    except OSError as exc:
        return CommandResult(127, "", str(exc))
    return CommandResult(process.returncode, process.stdout, process.stderr)


class Heard(enum.Enum):
    EVENT = "event"
    QUIET = "quiet"
    REFUSED = "refused"


def heard(result: CommandResult) -> Heard:
    if result.returncode == 0:
        return Heard.EVENT
    if result.returncode == LISTEN_TIMEOUT_EXIT:
        return Heard.QUIET
    return Heard.REFUSED


def event_resource(target: Target, repo_root: Path, runner: CommandRunner) -> str | PollingReason:
    """Return the pull request URL to subscribe to, or why this target polls."""
    if target.kind == TargetKind.RUN:
        return PollingReason.RUN_TARGET
    number = pr_number(target.value)
    url = re.fullmatch(r"https://github\.com/([^/]+/[^/]+)/pull/\d+/?", target.value)
    if url:
        return f"https://{EVENT_STREAM_HOST}/{url.group(1)}/pull/{number}"
    try:
        origin = resolve_origin(repo_root, runner)
    except ObserverError:
        return PollingReason.ORIGIN_UNRESOLVED
    if origin.host != EVENT_STREAM_HOST:
        return PollingReason.OTHER_HOST
    return f"https://{EVENT_STREAM_HOST}/{origin.slug}/pull/{number}"


class EventWake:
    """Pause between two reads: listen for a pull request event, or sleep."""

    def __init__(
        self,
        target: Target,
        repo_root: Path,
        runner: CommandRunner,
        listener: Listener,
        sleeper: Callable[[float], None],
    ) -> None:
        self._target = target
        self._repo_root = repo_root
        self._runner = runner
        self._listener = listener
        self._sleeper = sleeper
        self._resource: str | PollingReason | None = None
        self._detail = ""
        self._events = 0
        self._quiet_bound = 0.0

    def wait(self, interval_seconds: float, remaining_seconds: float) -> None:
        if self._resource is None:
            self._resource = event_resource(self._target, self._repo_root, self._runner)
        if isinstance(self._resource, PollingReason):
            self._sleeper(min(interval_seconds, remaining_seconds))
            return
        self._quiet_bound = min(QUIET_READ_SECONDS, max(interval_seconds, self._quiet_bound * 2))
        bound = max(1, int(min(self._quiet_bound, remaining_seconds)))
        result = self._listener(
            [
                *GH_PREFIX,
                "event",
                "listen",
                "--resource",
                self._resource,
                "--event",
                ",".join(PULL_REQUEST_EVENT_TYPES),
                "--timeout",
                f"{bound}s",
            ],
            self._repo_root,
            bound + LISTEN_GRACE_SECONDS,
        )
        outcome = heard(result)
        if outcome is Heard.EVENT:
            self._events += 1
        elif outcome is Heard.QUIET:
            return
        elif outcome is Heard.REFUSED:
            message = (result.stderr or result.stdout).strip().splitlines()
            self._detail = message[0][:DETAIL_LIMIT] if message else ""
            self._resource = PollingReason.LISTENER_REFUSED
            self._sleeper(min(interval_seconds, remaining_seconds))

    def report(self) -> WakeReport:
        if self._resource is None:
            return WakeReport(WakeSource.NONE, events=0)
        if isinstance(self._resource, PollingReason):
            return WakeReport(
                WakeSource.POLLING,
                events=self._events,
                reason=self._resource,
                detail=self._detail,
            )
        return WakeReport(WakeSource.EVENTS, events=self._events)
