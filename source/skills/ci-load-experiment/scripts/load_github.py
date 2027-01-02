"""The GitHub adapter. It reads pull requests and Actions runs through the GitHub CLI and writes nothing."""

from __future__ import annotations

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import TYPE_CHECKING, assert_never

from load_record import (
    RawChange,
    RawRun,
    RecordError,
    Result,
    Trigger,
    Window,
    is_object,
    moment,
    objects,
    text,
    whole,
)

if TYPE_CHECKING:
    from datetime import datetime

PAGE = 100
# GitHub returns at most 1,000 runs for one query, so the adapter asks for each day.
PAGES_FOR_A_DAY = 10
REQUESTS = 8


def _result(conclusion: object) -> Result | None:
    """The result of a finished run, or None for a run that has not finished."""
    match conclusion:
        case "success" | "neutral":
            return Result.PASSED
        case "cancelled" | "stale":
            return Result.CANCELLED
        case "skipped":
            return Result.SKIPPED
        case "failure" | "timed_out" | "action_required" | "startup_failure":
            return Result.FAILED
        case None:
            return None
        case other:
            msg = f"unknown conclusion {other!r}"
            raise RecordError(msg)


def _source(repository: object, branch: str) -> str:
    """GitHub names no repository for a deleted fork, in its changes and in its runs."""
    name = text(repository, "full_name") if is_object(repository) else ""
    return f"{name}:{branch}"


class GitHub:
    def __init__(self, repository: str) -> None:
        self.repository: str = repository
        self._trunk: str = text(self._object(f"repos/{repository}"), "default_branch")

    def _get(self, path: str) -> object:
        done = subprocess.run(["gh", "api", path], capture_output=True, text=True, check=False)
        if done.returncode:
            msg = f"gh api {path}: {done.stderr.strip()}"
            raise RecordError(msg)
        answer: object = json.loads(done.stdout)
        return answer

    def _object(self, path: str) -> dict[str, object]:
        answer = self._get(path)
        if not is_object(answer):
            msg = f"gh api {path}: not an object"
            raise RecordError(msg)
        return answer

    def trunk(self) -> str:
        return self._trunk

    def clone_url(self) -> str:
        return f"https://github.com/{self.repository}"

    def changes(self, window: Window) -> list[RawChange]:
        """Pull requests by their newest update, until a page ends before the window."""
        found: list[RawChange] = []
        page = 1
        while True:
            rows = objects(
                self._get(
                    f"repos/{self.repository}/pulls?state=all&sort=updated&direction=desc&per_page={PAGE}&page={page}"
                ),
                "pulls",
            )
            found += [
                self._change(row)
                for row in rows
                if moment(row.get("updated_at"), "updated_at") >= window.since
            ]
            if len(rows) < PAGE or moment(rows[-1].get("updated_at"), "updated_at") < window.since:
                return found
            page += 1

    def _change(self, row: dict[str, object]) -> RawChange:
        head, base = row.get("head"), row.get("base")
        if not is_object(head) or not is_object(base):
            msg = "a pull request has no head or no base"
            raise RecordError(msg)
        closed, landed, commit = (
            row.get("closed_at"),
            row.get("merged_at"),
            row.get("merge_commit_sha"),
        )
        return RawChange(
            number=whole(row.get("number"), "number"),
            source=_source(head.get("repo"), text(head, "ref")),
            base=text(base, "ref"),
            opened=moment(row.get("created_at"), "created_at"),
            closed=None if closed is None else moment(closed, "closed_at"),
            landed=None if landed is None else moment(landed, "merged_at"),
            landing_commit=commit if landed is not None and isinstance(commit, str) else None,
        )

    def runs(self, window: Window) -> list[RawRun]:
        queries = [(day, trigger) for day in window.days() for trigger in Trigger]
        with ThreadPoolExecutor(REQUESTS) as pool:
            answers = list(pool.map(self._day, *zip(*queries, strict=True)))
        unique = {
            run.identity: run
            for answer in answers
            for run in answer
            if window.since <= run.started < window.until
        }
        return list(unique.values())

    def _day(self, day: datetime, trigger: Trigger) -> list[RawRun]:
        match trigger:
            case Trigger.CHANGE:
                query = "event=pull_request"
            case Trigger.TRUNK:
                query = f"event=push&branch={self._trunk}"
            case _:
                assert_never(trigger)
        found: list[RawRun] = []
        for page in range(1, PAGES_FOR_A_DAY + 1):
            answer = self._object(
                f"repos/{self.repository}/actions/runs?{query}&per_page={PAGE}&page={page}&created={day:%Y-%m-%d}"
            )
            rows = objects(answer.get("workflow_runs"), "workflow_runs")
            for row in rows:
                result = _result(row.get("conclusion"))
                if result is not None:
                    created = moment(row.get("created_at"), "created_at")
                    found.append(
                        RawRun(
                            identity=str(whole(row.get("id"), "id")),
                            workflow=text(row, "path"),
                            trigger=trigger,
                            commit=text(row, "head_sha"),
                            source=_source(row.get("head_repository"), text(row, "head_branch")),
                            started=created,
                            ended=created + self._spent(row),
                            result=result,
                        )
                    )
            if len(rows) < PAGE:
                return found
        msg = (
            f"{PAGE * PAGES_FOR_A_DAY} runs or more on {day:%Y-%m-%d}; the provider hides the rest"
        )
        raise RecordError(msg)

    def _spent(self, run: dict[str, object]) -> timedelta:
        """The time of every attempt. The creation time stays, and the time between two attempts is no work."""
        earlier = [
            self._object(f"repos/{self.repository}/actions/runs/{run.get('id')}/attempts/{number}")
            for number in range(1, whole(run.get("run_attempt"), "run_attempt"))
        ]
        return sum(
            (
                moment(one.get("updated_at"), "updated_at")
                - moment(one.get("run_started_at"), "run_started_at")
                for one in (*earlier, run)
            ),
            timedelta(),
        )

    def jobs(self, run: RawRun) -> dict[str, float]:
        answer = self._object(
            f"repos/{self.repository}/actions/runs/{run.identity}/jobs?per_page={PAGE}"
        )
        jobs = objects(answer.get("jobs"), "jobs")
        if len(jobs) == PAGE:
            msg = f"run {run.identity} has {PAGE} jobs or more"
            raise RecordError(msg)
        spent: dict[str, float] = {}
        for job in jobs:
            if (
                job.get("conclusion") != "skipped"
                and job.get("started_at") is not None
                and job.get("completed_at") is not None
            ):
                took = moment(job.get("completed_at"), "completed_at") - moment(
                    job.get("started_at"), "started_at"
                )
                name = text(job, "name")
                spent[name] = spent.get(name, 0.0) + took.total_seconds() / 60
        return spent
