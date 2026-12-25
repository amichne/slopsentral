from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol

from ci_actions_scalars import normalized
from ci_actions_types import (
    INELIGIBLE_DURATION_CONCLUSIONS,
    DurationSample,
    ObserverError,
    TimeoutRecommendation,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


MIN_TIMEOUT_SECONDS = 30
MAX_TIMEOUT_SECONDS = 3300
# A percentile of fewer samples says little about the next run.
MIN_PERCENTILE_SAMPLES = 5


class DurationStore(Protocol):
    def append_duration(self, sample: DurationSample) -> None: ...


def recommend_timeout(
    durations: Sequence[int],
    *,
    source: str,
) -> TimeoutRecommendation:
    ordered = sorted(value for value in durations if value >= 0)
    if not ordered:
        seconds = 1800
    elif len(ordered) < MIN_PERCENTILE_SAMPLES:
        seconds = max(ordered) * 2 + 60
    else:
        seconds = math.ceil(percentile(ordered, 0.95) * 1.5 + 60)
    return TimeoutRecommendation(
        seconds=min(MAX_TIMEOUT_SECONDS, max(300, seconds)),
        source=source,
        sample_count=len(ordered),
        p50_seconds=percentile(ordered, 0.50) if ordered else None,
        p95_seconds=percentile(ordered, 0.95) if ordered else None,
        maximum_seconds=max(ordered) if ordered else None,
    )


def percentile(ordered: Sequence[int], quantile: float) -> int:
    if not ordered:
        msg = "cannot calculate a percentile without samples"
        raise ObserverError(msg)
    rank = max(1, math.ceil(quantile * len(ordered)))
    return ordered[rank - 1]


def eligible_durations(samples: Sequence[DurationSample]) -> list[int]:
    return [
        sample.duration_seconds
        for sample in samples
        if normalized(sample.conclusion).lower() not in INELIGIBLE_DURATION_CONCLUSIONS
    ]


def duration_sample_from_run_api(
    details: dict[str, Any],
    *,
    repository: str,
    observed_at: str | None = None,
) -> DurationSample:
    started = parse_utc(str(details["runStartedAt"]))
    updated = parse_utc(str(details["updatedAt"]))
    duration_seconds = max(0, math.ceil((updated - started).total_seconds()))
    return DurationSample(
        repository=repository,
        workflow=str(details["workflow"]),
        event=str(details.get("event") or "unknown"),
        run_id=str(details["runId"]),
        attempt=int(details["attempt"]),
        conclusion=str(details.get("conclusion") or "unknown"),
        run_started_at=str(details["runStartedAt"]),
        updated_at=str(details["updatedAt"]),
        duration_seconds=duration_seconds,
        observed_at=observed_at or utc_now(),
    )


def record_terminal_duration(
    store: DurationStore,
    details: dict[str, Any],
    *,
    repository: str,
    observed_at: str | None = None,
) -> DurationSample:
    sample = duration_sample_from_run_api(
        details,
        repository=repository,
        observed_at=observed_at,
    )
    store.append_duration(sample)
    return sample


def parse_utc(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        msg = f"invalid UTC timestamp: {value}"
        raise ObserverError(msg) from exc
    if parsed.tzinfo is None:
        msg = f"UTC timestamp is missing timezone: {value}"
        raise ObserverError(msg)
    return parsed.astimezone(UTC)


def utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def iso_from_epoch(value: float) -> str:
    return datetime.fromtimestamp(value, tz=UTC).isoformat().replace("+00:00", "Z")
