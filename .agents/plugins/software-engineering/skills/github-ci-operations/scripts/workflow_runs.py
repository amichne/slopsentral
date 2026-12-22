# ruff: noqa: INP001 -- a script in this directory imports this module by its path
"""Read saved responses of the GitHub endpoint that lists the jobs of a workflow run.

Only a job that completed with success gives a duration sample. Every other job keeps the
reason for its exclusion.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import TypeGuard


class InputProblem(StrEnum):
    MISSING = "MISSING"
    UNREADABLE = "UNREADABLE"
    NOT_UTF8 = "NOT_UTF8"
    NOT_JSON = "NOT_JSON"
    DUPLICATE_KEY = "DUPLICATE_KEY"
    NOT_JOBS_RESPONSE = "NOT_JOBS_RESPONSE"
    INCONSISTENT = "INCONSISTENT"
    NO_JOBS = "NO_JOBS"
    TRUNCATED = "TRUNCATED"


class UnusableInputError(Exception):
    """One input file gives no usable evidence."""

    def __init__(self, path: Path, problem: InputProblem, detail: str) -> None:
        super().__init__(detail)
        self.path: Path = path
        self.problem: InputProblem = problem
        self.detail: str = detail


class Exclusion(StrEnum):
    NOT_COMPLETED = "NOT_COMPLETED"
    NOT_SUCCESSFUL = "NOT_SUCCESSFUL"
    NO_POSITIVE_INTERVAL = "NO_POSITIVE_INTERVAL"


@dataclass(frozen=True, slots=True)
class Interval:
    started: datetime
    completed: datetime

    @property
    def seconds(self) -> float:
        return (self.completed - self.started).total_seconds()


@dataclass(frozen=True, slots=True)
class ObservedJob:
    job_id: int
    run_id: int
    attempt: int
    head_sha: str
    workflow_name: str | None
    name: str
    timing: Interval | Exclusion


@dataclass(frozen=True, slots=True)
class Run:
    run_id: int
    head_sha: str
    jobs: tuple[ObservedJob, ...]


def read_text(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8")
    except FileNotFoundError as error:
        raise UnusableInputError(path, InputProblem.MISSING, "the file does not exist") from error
    except OSError as error:
        raise UnusableInputError(path, InputProblem.UNREADABLE, error.strerror or "") from error
    except UnicodeDecodeError as error:
        raise UnusableInputError(path, InputProblem.NOT_UTF8, str(error)) from error


def _is_map(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def _is_list(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


class _DuplicateKeyError(Exception):
    pass


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKeyError(key)
        result[key] = value
    return result


def _documents(path: Path, text: str) -> list[object]:
    """Read one response, the pages of `--paginate`, or the array of `--slurp`."""
    decoder = json.JSONDecoder(object_pairs_hook=_unique_keys)
    documents: list[object] = []
    rest = text.strip()
    while rest:
        try:
            document, end = decoder.raw_decode(rest)
        except _DuplicateKeyError as error:
            raise UnusableInputError(
                path, InputProblem.DUPLICATE_KEY, f"one object repeats the key {error}"
            ) from error
        except (ValueError, RecursionError) as error:
            raise UnusableInputError(path, InputProblem.NOT_JSON, str(error)) from error
        documents.extend(document if _is_list(document) else [document])
        rest = rest[end:].lstrip()
    return documents


def _instant(text: str) -> datetime:
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        message = "the timestamp has no time zone"
        raise ValueError(message)
    return value


def _timing(record: dict[str, object]) -> Interval | Exclusion:
    started, completed = record.get("started_at"), record.get("completed_at")
    if (
        record.get("status") != "completed"
        or not isinstance(started, str)
        or not isinstance(completed, str)
    ):
        return Exclusion.NOT_COMPLETED
    if record.get("conclusion") != "success":
        return Exclusion.NOT_SUCCESSFUL
    interval = Interval(_instant(started), _instant(completed))
    return interval if interval.seconds > 0 else Exclusion.NO_POSITIVE_INTERVAL


def _job(path: Path, record: object) -> ObservedJob:
    if _is_map(record):
        job_id, run_id = record.get("id"), record.get("run_id")
        attempt, head_sha = record.get("run_attempt"), record.get("head_sha")
        name, workflow_name = record.get("name"), record.get("workflow_name")
        if (
            isinstance(job_id, int)
            and isinstance(run_id, int)
            and isinstance(attempt, int)
            and isinstance(head_sha, str)
            and isinstance(name, str)
            and isinstance(workflow_name, str | None)
        ):
            try:
                timing = _timing(record)
            except ValueError as error:
                raise UnusableInputError(
                    path, InputProblem.NOT_JOBS_RESPONSE, f"{name} has an unusable timestamp"
                ) from error
            return ObservedJob(job_id, run_id, attempt, head_sha, workflow_name, name, timing)
    raise UnusableInputError(
        path, InputProblem.NOT_JOBS_RESPONSE, "a job lacks a field of the jobs endpoint"
    )


def _file_jobs(path: Path) -> tuple[list[ObservedJob], int]:
    documents = _documents(path, read_text(path))
    jobs: list[ObservedJob] = []
    totals: list[int] = []
    for document in documents:
        records = document.get("jobs") if _is_map(document) else None
        total = document.get("total_count") if _is_map(document) else None
        if not _is_list(records) or not isinstance(total, int):
            raise UnusableInputError(
                path,
                InputProblem.NOT_JOBS_RESPONSE,
                "expected `total_count` and `jobs` from actions/runs/ID/jobs",
            )
        jobs.extend(_job(path, record) for record in records)
        totals.append(total)
    if not jobs:
        raise UnusableInputError(path, InputProblem.NO_JOBS, "the response lists no job")
    if len({job.run_id for job in jobs}) != 1:
        raise UnusableInputError(
            path, InputProblem.NOT_JOBS_RESPONSE, "one file must hold the jobs of one run"
        )
    return jobs, max(totals)


def read_runs(paths: Sequence[Path]) -> tuple[Run, ...]:
    """Group the jobs by run. A repeated record counts once, and a missing page is an error."""
    runs: dict[int, dict[tuple[str, object], ObservedJob]] = {}
    for path in paths:
        jobs, total = _file_jobs(path)
        found = len({job.job_id for job in jobs})
        if found < total:
            raise UnusableInputError(
                path, InputProblem.TRUNCATED, f"the file holds {found} of {total} jobs"
            )
        if found > total:
            raise UnusableInputError(
                path, InputProblem.INCONSISTENT, f"the file holds {found} jobs but counts {total}"
            )
        known = runs.get(jobs[0].run_id, {}).values()
        if len({job.head_sha for job in (*known, *jobs)}) > 1:
            raise UnusableInputError(
                path, InputProblem.INCONSISTENT, "one run has more than one head SHA"
            )
        # A partial rerun lists an earlier success again with a new ID and the same times.
        for job in jobs:
            key = job.timing if isinstance(job.timing, Interval) else job.job_id
            _ = runs.setdefault(job.run_id, {}).setdefault((job.name, key), job)
    return tuple(
        Run(run_id, next(iter(jobs.values())).head_sha, tuple(jobs.values()))
        for run_id, jobs in runs.items()
    )
