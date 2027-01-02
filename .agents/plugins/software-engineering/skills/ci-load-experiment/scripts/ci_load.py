#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = []
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Record the CI load of a repository, and replay that load through other landing policies.

    ci_load.py collect --provider github --repository OWNER/NAME --since DAY --until DAY --cache DIR --output FILE
    ci_load.py hours RECORD...
    ci_load.py held RECORD... [--within MINUTES] [--shifts COUNT]
    ci_load.py replay RECORD... --since DAY --until DAY
            --patience MINUTES --hold MINUTES --quiet MINUTES

`collect` reads a provider and a bare clone in DIR. Every other command reads only records, so it runs
offline and gives the same answer each time. Days are UTC, and `--until` is the first day outside.
To support another CI provider, write one class that satisfies `Provider` in load_record.py and add it
to `PROVIDERS`.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import TYPE_CHECKING

from load_git import Repository
from load_github import GitHub
from load_record import (
    Base,
    Change,
    Load,
    Push,
    PushKind,
    RecordError,
    Result,
    Trigger,
    TrunkRun,
    Window,
    read,
    write,
)
from load_replay import Rule, Span, held_metrics, metrics

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from load_git import Head
    from load_record import Provider, RawChange, RawRun

PROVIDERS: Mapping[str, Callable[[str], Provider]] = {"github": GitHub}
# Green runs of one workflow that set its price.
SAMPLE = 6
REQUESTS = 8
# A run can start shortly before the provider records the change as open.
EARLY = timedelta(minutes=2)
SEED = 20270102


def minutes(run: RawRun) -> float:
    return (run.ended - run.started).total_seconds() / 60


class Prices:
    """The price of each run type: the median of a few green runs, or of other runs when none is green."""

    def __init__(self, provider: Provider, runs: Sequence[RawRun]) -> None:
        known: dict[tuple[str, Trigger], dict[Result, list[RawRun]]] = {}
        for run in runs:
            if run.result is not Result.SKIPPED:
                results = known.setdefault((run.workflow, run.trigger), {})
                results.setdefault(run.result, []).append(run)
        priced = {
            key: next(
                results[one]
                for one in (Result.PASSED, Result.FAILED, Result.CANCELLED)
                if one in results
            )[:SAMPLE]
            for key, results in known.items()
        }
        sample = [(key, run) for key, found in priced.items() for run in found]
        with ThreadPoolExecutor(REQUESTS) as pool:
            spent = list(pool.map(provider.jobs, [run for _, run in sample]))
        cost: dict[tuple[str, Trigger], list[float]] = defaultdict(list)
        job_cost: dict[tuple[str, str, Trigger], list[float]] = defaultdict(list)
        for (key, _), value in zip(sample, spent, strict=True):
            cost[key].append(sum(value.values()))
            for job, spent_minutes in value.items():
                job_cost[key[0], job, key[1]].append(spent_minutes)
        self._cost: dict[tuple[str, Trigger], float] = {
            key: median(values) for key, values in cost.items()
        }
        self._wall: dict[tuple[str, Trigger], float] = {
            key: median(minutes(run) for run in found) for key, found in priced.items()
        }

        # A job repeats work when the same workflow runs a job of the same name for a change.
        self._repeated: dict[str, float] = defaultdict(float)
        for (workflow, job, trigger), values in job_cost.items():
            if trigger is Trigger.TRUNK and (workflow, job, Trigger.CHANGE) in job_cost:
                self._repeated[workflow] += median(values)

    def repeated(self, run: RawRun) -> float:
        return min(self.of(run), self._repeated.get(run.workflow, 0.0))

    def of(self, run: RawRun) -> float:
        key = (run.workflow, run.trigger)
        match run.result:
            case Result.SKIPPED:
                return 0.0
            case Result.CANCELLED:
                usual = self._wall[key]
                return self._cost[key] * min(1.0, minutes(run) / usual) if usual else 0.0
            case Result.PASSED | Result.FAILED:
                return self._cost[key]


def worst(runs: Sequence[RawRun]) -> Result:
    found = {run.result for run in runs}
    return next(
        one
        for one in (Result.FAILED, Result.CANCELLED, Result.PASSED, Result.SKIPPED)
        if one in found
    )


def owner(run: RawRun, changes: Sequence[RawChange], until: datetime) -> RawChange | None:
    """The change that started the run: the newest one that was open, or the one that was open closest in time.

    One branch can serve a second change soon after the first one closed, and no run belongs to both.
    """

    def outside(one: RawChange) -> timedelta:
        return max(one.opened - run.started, run.started - (one.closed or until), timedelta())

    return min(
        (one for one in changes if outside(one) <= EARLY),
        key=lambda one: (outside(one), run.started - one.opened),
        default=None,
    )


def runs_by_change(
    runs: Sequence[RawRun], changes: Sequence[RawChange], until: datetime
) -> Mapping[int, Sequence[RawRun]]:
    sharing: dict[str, list[RawChange]] = defaultdict(list)
    for one in changes:
        sharing[one.source].append(one)
    found: dict[int, list[RawRun]] = {one.number: [] for one in changes}
    for run in runs:
        if run.trigger is not Trigger.CHANGE:
            continue
        started_by = owner(run, sharing[run.source], until)
        if started_by is not None:
            found[started_by.number].append(run)
    return found


def collect(provider_name: str, repository: str, window: Window, cache: Path) -> Load:
    provider = PROVIDERS[provider_name](repository)
    trunk = provider.trunk()
    git = Repository(cache / f"{repository.replace('/', '--')}.git", provider.clone_url(), trunk)
    raw, runs = provider.changes(window), provider.runs(window)
    prices = Prices(provider, runs)
    ordered = sorted(runs, key=lambda one: one.started)
    by_change = runs_by_change(ordered, raw, window.until)
    by_trunk: dict[str, list[RawRun]] = defaultdict(list)
    for run in ordered:
        if run.trigger is Trigger.TRUNK:
            by_trunk[run.commit].append(run)
    # The newest run comes first, so the time of the first run of a head stays.
    newest = sorted(runs, key=lambda one: one.started, reverse=True)
    heads = git.heads(
        {run.commit: run.started.timestamp() for run in newest if run.trigger is Trigger.CHANGE}
    )
    landings = {one.landing_commit: one.number for one in raw if one.landing_commit is not None}

    def base(head: Head) -> Base | None:
        commit = git.landing(head.base)
        if commit is None:
            return None
        before = f"{commit.identity}^"
        shares = commit.identity in landings and bool(
            git.files(before, commit.identity) & head.files
        )
        return Base(
            window.minutes(datetime.fromtimestamp(commit.at, UTC)),
            landings.get(commit.identity),
            shares,
        )

    def change(one: RawChange) -> tuple[Change, tuple[str, ...]] | None:
        pushed: dict[str, list[RawRun]] = {}
        for run in by_change[one.number]:
            pushed.setdefault(run.commit, []).append(run)
        pushes: list[Push] = []
        previous: tuple[str, Head | None] | None = None
        for commit, started in pushed.items():
            head, at = heads.get(commit), started[0].started
            pushes.append(
                Push(
                    at=window.minutes(at),
                    kind=git.kind(previous, head, at.timestamp()),
                    result=worst(started),
                    runner_minutes=round(sum(prices.of(run) for run in started), 2),
                    wall_minutes=round(max(minutes(run) for run in started), 2),
                    authored=window.minutes(datetime.fromtimestamp(head.authored, UTC))
                    if head
                    else window.minutes(at),
                    committed=window.minutes(datetime.fromtimestamp(head.committed, UTC))
                    if head
                    else window.minutes(at),
                    base=base(head) if head else None,
                )
            )
            previous = (commit, head)
        if previous is None:
            return None
        # A landing after the window is unknown to the record, so a later collection gives the same answer.
        # A merge into another branch is no landing: its content can reach the default branch later, or never.
        arrived = one.base == trunk or (
            one.landing_commit is not None and git.landing(one.landing_commit) is not None
        )
        landed = (
            window.minutes(one.landed)
            if arrived and one.landed is not None and one.landed < window.until
            else None
        )
        return Change(
            one.number, window.minutes(one.opened), landed, one.base != trunk, tuple(pushes)
        ), tuple(pushed)

    with ThreadPoolExecutor(REQUESTS) as pool:
        found = sorted(
            (item for item in pool.map(change, raw) if item is not None),
            key=lambda item: (item[0].opened, item[0].number),
        )
    final = {one.number: (pushed[-1], one.pushes[-1].result) for one, pushed in found}
    # Landings whose tree the change's own run had already passed.
    proven = {
        commit
        for commit, change_number in landings.items()
        if change_number in final
        and final[change_number][1] is Result.PASSED
        and final[change_number][0] in heads
        and git.landing(commit) is not None
        and git.tree(commit) == git.tree(final[change_number][0])
    }
    return Load(
        provider_name, repository, window.since, window.until,
        tuple(one for one, _ in found),
        tuple(
            sorted(
                (
                    TrunkRun(
                        window.minutes(started[0].started), worst(started), round(sum(prices.of(run) for run in started), 2),
                        round(max(minutes(run) for run in started), 2),
                        round(sum(prices.repeated(run) for run in started), 2) if commit in proven else 0.0,
                    )
                    for commit, started in by_trunk.items()
                ),
                key=lambda one: one.at,
            )
        ),
        conflicts(git, found, heads),
    )  # fmt: skip


def conflicts(
    git: Repository, found: Sequence[tuple[Change, tuple[str, ...]]], heads: Mapping[str, Head]
) -> tuple[tuple[int, int], ...]:
    """The changes whose heads conflicted when the first of the two landed.

    The last heads are not enough: a change that was then rebuilt on the other one conflicts no more.
    """

    def clash(one: str, other: str) -> bool:
        old, new = heads.get(one), heads.get(other)
        return (
            old is not None
            and new is not None
            and bool(old.files & new.files)
            and git.conflict(one, other)
        )

    pairs: list[tuple[int, int]] = []
    for at, (older, old_heads) in enumerate(found):
        for newer, new_heads in found[at + 1 :]:
            if older.landed is None or newer.opened >= older.landed:
                break
            # The command that orders changes compares the heads of this time.
            until = older.landed if newer.landed is None else min(older.landed, newer.landed)
            one, other = head_at(older, old_heads, until), head_at(newer, new_heads, until)
            if one is not None and other is not None and clash(one, other):
                pairs.append((older.number, newer.number))
    return tuple(pairs)


def head_at(one: Change, pushed: Sequence[str], until: float) -> str | None:
    """The newest head that the change had before a time."""
    return next(
        (
            head
            for push, head in zip(reversed(one.pushes), reversed(pushed), strict=True)
            if push.at < until
        ),
        None,
    )


def hours(loads: Sequence[Load]) -> dict[str, float]:
    spent: dict[str, float] = defaultdict(float)
    for load in loads:
        for one in load.changes:
            for push in one.pushes:
                spent[f"hours.change.{push.kind.value}"] += push.runner_minutes / 60
                spent[f"count.change.{push.kind.value}"] += 1
        for run in load.trunk_runs:
            spent["hours.trunk"] += run.runner_minutes / 60
            spent["count.trunk"] += 1
    spent["count.changes"] = sum(len(load.changes) for load in loads)
    spent["count.conflicting_pairs"] = sum(len(load.conflicts) for load in loads)
    spent["count.unmeasured_pushes"] = sum(
        push.kind is PushKind.UNKNOWN
        for load in loads
        for one in load.changes
        for push in one.pushes
    )
    return dict(sorted(spent.items()))


def day(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=UTC)


def replay(
    loads: Sequence[Load], since: datetime, until: datetime, rule: Rule
) -> Mapping[str, float]:
    starts = {load.since for load in loads}
    if len(starts) != 1:
        msg = "the records must start on the same day"
        raise RecordError(msg)
    window = Window(starts.pop(), until)
    return metrics(loads, Span(window.minutes(since), window.minutes(until)), rule)


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    collected = commands.add_parser("collect")
    _ = collected.add_argument("--provider", choices=sorted(PROVIDERS), required=True)
    _ = collected.add_argument("--repository", required=True)
    _ = collected.add_argument("--cache", type=Path, required=True)
    _ = collected.add_argument("--output", type=Path, required=True)
    replayed = commands.add_parser("replay")
    for one in (collected, replayed):
        _ = one.add_argument("--since", type=day, required=True)
        _ = one.add_argument("--until", type=day, required=True)
    _ = replayed.add_argument("--patience", type=float, required=True)
    _ = replayed.add_argument("--hold", type=float, required=True)
    _ = replayed.add_argument("--quiet", type=float, required=True)
    waited = commands.add_parser("held")
    _ = waited.add_argument("--within", type=float, default=15.0)
    _ = waited.add_argument("--shifts", type=int, default=2000)
    for one in (replayed, waited, commands.add_parser("hours")):
        _ = one.add_argument("records", type=Path, nargs="+")
    options = parser.parse_args(arguments)
    try:
        if options.command == "collect":
            output: Path = options.output
            load = collect(
                options.provider,
                options.repository,
                Window(options.since, options.until),
                options.cache,
            )
            _ = output.write_text(write(load), encoding="utf-8")
            print(
                json.dumps(
                    {
                        "type": "RECORDED",
                        "changes": len(load.changes),
                        "trunkRuns": len(load.trunk_runs),
                        "conflicts": len(load.conflicts),
                    }
                )
            )
            return 0
        records: list[Path] = options.records
        loads = [read(path.read_text(encoding="utf-8")) for path in records]
        match str(options.command):
            case "hours":
                answer: Mapping[str, float] = hours(loads)
            case "held":
                answer = held_metrics(loads, options.within, options.shifts, SEED)
            case "replay":
                answer = replay(
                    loads,
                    options.since,
                    options.until,
                    Rule(options.patience, options.hold, options.quiet),
                )
            case unknown:
                raise AssertionError(unknown)
    except (RecordError, OSError) as error:
        print(json.dumps({"type": "REJECTED", "detail": str(error)}), file=sys.stderr)
        return 2
    print(json.dumps({key: round(value, 4) for key, value in answer.items()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
