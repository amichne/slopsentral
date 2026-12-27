from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ci_actions_duration import iso_from_epoch, parse_utc
from ci_actions_types import (
    ActiveRequest,
    ObserverError,
    Outcome,
    Snapshot,
    Target,
    TransientObserverError,
    WaitPredicate,
    WaitResult,
)

if TYPE_CHECKING:
    from collections.abc import Callable


MAX_CONSECUTIVE_ERRORS = 3


@dataclass(frozen=True, slots=True)
class Pacing:
    """The clock and the pause between two reads."""

    now_epoch: Callable[[], float]
    # Receives the current interval and the time left before expiry.
    wait: Callable[[float, float], None]
    interval_seconds: int = 10
    max_interval_seconds: int = 60


def await_event(
    request: ActiveRequest,
    *,
    fetch: Callable[[Target], Snapshot],
    pacing: Pacing,
    on_change: Callable[[Snapshot], None] | None = None,
    latest_observation: Snapshot | None = None,
) -> WaitResult:
    started_epoch = pacing.now_epoch()
    expires_epoch = parse_utc(request.expires_at).timestamp()
    current_interval = pacing.interval_seconds
    polls = 0
    consecutive_errors = 0
    latest = latest_observation or request.baseline

    def completed(outcome: Outcome) -> WaitResult:
        return WaitResult(
            target=request.target,
            predicate=request.predicate,
            outcome=outcome,
            previous=request.baseline,
            current=latest,
            polls=polls,
            started_at=iso_from_epoch(started_epoch),
            finished_at=iso_from_epoch(pacing.now_epoch()),
            timeout=request.timeout,
            failure_logs=[],
        )

    while True:
        previous_key = latest.state_key
        try:
            latest = fetch(request.target)
        except TransientObserverError as exc:
            consecutive_errors += 1
            if consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                msg = f"observation failed after {consecutive_errors} attempts: {exc}"
                raise ObserverError(msg) from exc
        else:
            consecutive_errors = 0
            polls += 1
            if on_change is not None and latest.state_key != previous_key:
                on_change(latest)
            if event_satisfied(request, latest):
                return completed(latest.outcome)
        remaining = expires_epoch - pacing.now_epoch()
        if remaining <= 0:
            return completed(Outcome.TIMEOUT)
        pacing.wait(current_interval, remaining)
        current_interval = next_interval(current_interval, pacing.max_interval_seconds)


def next_interval(current: int, maximum: int) -> int:
    return min(maximum, max(current + 1, current * 2))


def event_satisfied(request: ActiveRequest, latest: Snapshot) -> bool:
    if request.predicate == WaitPredicate.STATUS_CHANGE:
        return latest.state_key != request.baseline.state_key
    return latest.outcome != Outcome.PENDING
