"""Replay a small load by hand-checked numbers, and classify pushes in a real Git repository."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import combinations
from pathlib import Path
from typing import TYPE_CHECKING, override

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import ci_load  # noqa: E402 - the script directory is not an installed package.
from load_git import Repository  # noqa: E402
from load_github import GitHub, _source  # noqa: E402
from load_record import (  # noqa: E402
    Base,
    Change,
    Load,
    Push,
    PushKind,
    RawChange,
    RawRun,
    RecordError,
    Result,
    Trigger,
    TrunkRun,
    Window,
    read,
    write,
)
from load_replay import (  # noqa: E402
    Rule,
    Span,
    full_run,
    held,
    lane,
    observed,
    shared,
    stack_everything,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

START = datetime(2027, 1, 1, tzinfo=UTC)
DAY = Span(0, 1440)


def push(at: float, kind: PushKind = PushKind.FIRST, authored: float | None = None) -> Push:
    return Push(
        at,
        kind,
        Result.PASSED,
        30,
        10,
        at if authored is None else authored,
        at,
        Base(0, None, shares_files=False),
    )


def change(number: int, opened: float, landed: float, *pushes: Push) -> Change:
    return Change(number, opened, landed, stacked=False, pushes=pushes or (push(opened),))


def load(*changes: Change, conflicts: tuple[tuple[int, int], ...] = ()) -> Load:
    runs = tuple(TrunkRun(one.landed or 0, Result.PASSED, 40, 20, 15) for one in changes)
    return Load("test", "owner/name", START, START + timedelta(days=1), changes, runs, conflicts)


def test_a_record_survives_a_round_trip() -> None:
    one = load(change(1, 0, 20), change(2, 5, 30), conflicts=((1, 2),))
    assert read(write(one)) == one


@pytest.mark.parametrize(
    "old", ['"schemaVersion": 1', '"kind":"FIRST"', '"runnerMinutes":30', '"conflicts": [[1, 2]]']
)
def test_a_damaged_record_is_refused(old: str) -> None:
    text = write(load(change(1, 0, 20), change(2, 5, 30), conflicts=((1, 2),)))
    assert old in text
    with pytest.raises(RecordError):
        _ = read(text.replace(old, old.split(":")[0] + ': "x"', 1))


def test_the_observed_cost_is_every_push_and_every_landing() -> None:
    assert observed(load(change(1, 0, 20), change(2, 5, 30)), DAY).runner_minutes == 2 * 30 + 2 * 40


def test_the_lane_removes_the_second_run_of_a_conflict() -> None:
    one = load(
        change(1, 0, 20),
        change(2, 5, 60, push(5), push(25, PushKind.CONFLICT)),
        conflicts=((1, 2),),
    )
    outcome, runs = lane(one, DAY, Rule(patience=0, hold=0, quiet=0))
    assert (outcome.change_minutes, len(runs), outcome.delays) == (60, 2, (0, 0))


def test_a_push_that_can_hold_new_work_keeps_its_run() -> None:
    one = load(
        change(1, 0, 20),
        change(2, 5, 60, push(5), push(25, PushKind.CONTENT_AND_BASE)),
        conflicts=((1, 2),),
    )
    assert lane(one, DAY, Rule(patience=0, hold=0, quiet=0))[0].change_minutes == 90
    assert stack_everything(one, DAY).change_minutes == 90


def test_a_wait_reaches_every_change_above() -> None:
    chain = load(change(1, 0, 100), change(2, 1, 90), change(3, 2, 95), conflicts=((1, 2), (2, 3)))
    outcome, runs = lane(chain, DAY, Rule(patience=100, hold=0, quiet=0))
    assert (outcome.delays, len(runs)) == ((0, 10, 5), 1)


def test_a_held_stack_lands_as_one_unit() -> None:
    chain = load(
        change(1, 0, 100), change(2, 1, 110), change(3, 2, 120), conflicts=((1, 2), (2, 3))
    )
    outcome, runs = lane(chain, DAY, Rule(patience=100, hold=10, quiet=0))
    assert (outcome.delays, len(runs)) == ((20, 10, 0), 1)


def test_a_change_never_lands_before_a_parent_that_was_held() -> None:
    fan = load(
        change(1, 0, 100),
        change(2, 1, 111),
        change(3, 2, 109),
        change(4, 3, 118),
        conflicts=((1, 2), (1, 3), (1, 4)),
    )
    outcome, runs = lane(fan, DAY, Rule(patience=100, hold=10, quiet=0))
    assert (outcome.delays, len(runs)) == ((18, 7, 9, 0), 1)


def test_a_waiting_change_runs_again_after_its_parent_changed() -> None:
    one = load(
        change(1, 0, 100, push(0), push(50, PushKind.CONTENT)),
        change(2, 5, 60),
        conflicts=((1, 2),),
    )
    assert lane(one, DAY, Rule(patience=100, hold=0, quiet=0))[0].change_minutes == 120


def test_a_change_lands_after_the_run_that_includes_its_parent() -> None:
    parent = change(1, 0, 110, push(0), push(95, PushKind.CONTENT))
    child = change(2, 5, 70, replace(push(5), wall_minutes=60))
    one = load(parent, child, conflicts=((1, 2),))
    # The run with the parent's last content starts at 95 and takes 60 minutes. The child wanted to land at 70.
    for outcome in (
        lane(one, DAY, Rule(patience=100, hold=0, quiet=0))[0],
        stack_everything(one, DAY),
    ):
        assert sorted(outcome.delays) == [0, 85]


def test_a_change_two_layers_down_also_starts_a_repeated_run() -> None:
    whole = replace(push(5), runner_minutes=20, wall_minutes=60)
    one = load(
        change(1, 0, 110, push(0), push(95, PushKind.CONTENT)),
        change(2, 5, 70, whole),
        change(3, 6, 70, whole),
        conflicts=((1, 2), (2, 3)),
    )
    result = lane(one, DAY, Rule(patience=100, hold=0, quiet=0))[0]
    assert sorted(result.delays) == [0, 85, 85]
    assert result.change_minutes == sum(push.runner_minutes for push in one.changes[0].pushes) + 80


def test_many_changes_that_all_conflict_are_replayed_quickly() -> None:
    count = 60
    one = load(
        *(change(number, number, 100 + number, push(number)) for number in range(1, count + 1)),
        conflicts=tuple(combinations(range(1, count + 1), 2)),
    )
    # One visit for each path between two changes would need 2 ** 58 visits.
    result = lane(one, DAY, Rule(patience=100, hold=0, quiet=0))[0]
    assert len(result.landed) == count


def test_one_more_run_costs_a_whole_run() -> None:
    stopped = replace(push(0), result=Result.CANCELLED, runner_minutes=3, wall_minutes=1)
    failed = replace(push(5), result=Result.FAILED, runner_minutes=12)
    whole = replace(push(9), runner_minutes=30)
    assert full_run(change(1, 0, 50, stopped, whole)) == whole
    assert full_run(change(1, 0, 50, stopped, failed)) == failed


def test_a_run_that_another_landing_started_stays() -> None:
    apart = replace(
        load(change(1, 0, 100), change(2, 1, 50), change(3, 2, 51), conflicts=((1, 2),)),
        trunk_runs=tuple(TrunkRun(at, Result.PASSED, 40, 20, 15) for at in (51, 100)),
    )
    assert len(lane(apart, DAY, Rule(patience=100, hold=0, quiet=0))[1]) == 2


def test_a_run_moves_with_its_landing() -> None:
    one = load(change(1, 85, 100), change(2, 0, 125), change(3, 0, 130))
    outcome, runs = lane(one, DAY, Rule(patience=0, hold=0, quiet=20))
    assert [run.at for run in runs] == [115, 125, 130]
    assert outcome.delays == (0, 0, 15)
    assert shared(outcome, runs).trunk_minutes == 2 * 40


def test_a_change_without_a_conflict_waits_for_nothing() -> None:
    one = load(change(1, 0, 500), change(2, 5, 30))
    assert lane(one, DAY, Rule(patience=1000, hold=0, quiet=0))[0].delays == (0, 0)
    assert stack_everything(one, DAY).delays == (0, 470)


def test_the_quiet_period_joins_a_review_round_and_delays_only_a_quick_landing() -> None:
    late = change(1, 0, 100, push(0), push(15, PushKind.CONTENT))
    quick = change(2, 0, 30, push(0), push(15, PushKind.CONTENT))
    assert lane(load(late), DAY, Rule(0, 0, quiet=20))[0].change_minutes == 30
    assert lane(load(late), DAY, Rule(0, 0, quiet=15))[0].change_minutes == 30
    assert lane(load(late), DAY, Rule(0, 0, quiet=14))[0].change_minutes == 60
    assert lane(load(late, quick), DAY, Rule(0, 0, quiet=20))[0].delays == (0, 15)


def test_a_shared_run_covers_the_landings_that_wait() -> None:
    one = load(change(1, 0, 100), change(2, 0, 105), change(3, 0, 110), change(4, 0, 300))
    outcome = shared(observed(one, DAY), one.trunk_runs)
    assert outcome.trunk_minutes == 3 * 40
    assert outcome.verification == (20, 35, 30, 20)


def test_work_written_before_a_landing_and_opened_after_it_is_held() -> None:
    first = change(1, 0, 100)
    waited = change(2, 105, 200, push(105, authored=60))
    fresh = replace(waited, pushes=(push(105, authored=101),))
    assert held([load(first, waited)], within=15, shifts=50, seed=1).count == 1
    assert held([load(first, fresh)], within=15, shifts=50, seed=1).count == 0
    assert held([load(first, waited)], within=4, shifts=50, seed=1).count == 0


# A provider and a repository


def git(directory: Path, at: int, *arguments: str) -> str:
    moment = (START + timedelta(minutes=at)).isoformat()
    environment = {
        "GIT_AUTHOR_DATE": moment,
        "GIT_COMMITTER_DATE": moment,
        "PATH": "/usr/bin:/bin:/usr/local/bin",
        "GIT_CONFIG_GLOBAL": "/dev/null",
    }
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid")
    return subprocess.run(
        ["git", "-C", str(directory), *identity, *arguments],
        check=True,
        capture_output=True,
        text=True,
        env=environment,
    ).stdout.strip()


def commit(directory: Path, at: int, branch: str, start: str, files: Mapping[str, str]) -> str:
    _ = git(directory, at, "switch", "--quiet", "--force-create", branch, start)
    for name, text in files.items():
        _ = (directory / name).write_text(text)
    _ = git(directory, at, "add", "--all")
    _ = git(directory, at, "commit", "--quiet", "--message", f"{branch} {at}")
    return git(directory, at, "rev-parse", "HEAD")


class Recorded:
    """A provider without a network: one change of four pushes, and the change that landed below it."""

    def __init__(self, directory: Path) -> None:
        self.directory: Path = directory
        _ = commit(directory, 1, "main", "main", {"one.txt": "a\n", "two.txt": "a\n"})
        # The runs start with the pushes, at these minutes.
        self.times: tuple[int, ...] = (10, 20, 40, 60)
        self.heads: list[str] = [commit(directory, 10, "work", "main", {"one.txt": "b\n"})]
        self.heads.append(commit(directory, 20, "work", "work", {"one.txt": "c\n"}))
        self.landing: str = commit(directory, 30, "main", "main", {"two.txt": "b\n"})
        self.heads.append(commit(directory, 40, "work", "main", {"one.txt": "c\n"}))
        self.conflict: str = commit(directory, 50, "main", "main", {"one.txt": "d\n"})
        self.heads.append(commit(directory, 60, "work", "main", {"one.txt": "c\n"}))

    def trunk(self) -> str:
        return "main"

    def clone_url(self) -> str:
        return str(self.directory)

    def changes(self, window: Window) -> Sequence[RawChange]:
        at = window.since + timedelta(minutes=10)
        # A fork has a change of the same branch name, and no run of it belongs to the first change.
        return (
            RawChange(1, "own:work", "main", at, None, None, None),
            RawChange(2, "fork:work", "main", at, None, None, None),
        )

    def runs(self, window: Window) -> Sequence[RawRun]:
        def run(commit: str, at: int, trigger: Trigger, source: str = "own:work") -> RawRun:
            started = window.since + timedelta(minutes=at)
            return RawRun(
                f"{source} {commit}",
                "ci",
                trigger,
                commit,
                source,
                started,
                started + timedelta(minutes=5),
                Result.PASSED,
            )

        work = [
            run(head, at, Trigger.CHANGE) for head, at in zip(self.heads, self.times, strict=True)
        ]
        work.append(run(self.heads[0], 15, Trigger.CHANGE, "fork:work"))
        return [*work, run(self.landing, 30, Trigger.TRUNK), run(self.conflict, 50, Trigger.TRUNK)]

    def jobs(self, run: RawRun) -> Mapping[str, float]:
        return {"test": 4.0, "publish": 2.0} if run.trigger is Trigger.TRUNK else {"test": 4.0}


def test_a_head_that_a_merge_commit_landed_is_still_measured(tmp_path: Path) -> None:
    server = tmp_path / "server"
    _ = subprocess.run(["git", "init", "--quiet", "--initial-branch=main", str(server)], check=True)
    _ = git(server, 0, "commit", "--quiet", "--allow-empty", "--message", "start")
    start = git(server, 0, "rev-parse", "HEAD")
    head = commit(server, 10, "work", "main", {"one.txt": "a\n"})
    _ = git(server, 20, "switch", "--quiet", "main")
    _ = git(server, 20, "merge", "--quiet", "--no-ff", "--message", "land", "work")
    found = Repository(tmp_path / "clone.git", str(server), "main").heads(
        {head: (START + timedelta(minutes=11)).timestamp()}
    )
    assert (found[head].base, found[head].files) == (start, {"one.txt"})


def test_git_says_why_each_push_happened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    server = tmp_path / "server"
    _ = subprocess.run(["git", "init", "--quiet", "--initial-branch=main", str(server)], check=True)
    _ = git(server, 0, "commit", "--quiet", "--allow-empty", "--message", "start")
    provider = Recorded(server)
    for turn, head in enumerate(provider.heads):
        _ = git(server, 0, "update-ref", f"refs/pull/1/{turn}", head)

    def connect(_repository: str) -> Recorded:
        return provider

    monkeypatch.setattr(ci_load, "PROVIDERS", {"test": connect})
    found = ci_load.collect(
        "test", "owner/name", Window(START, START + timedelta(days=1)), tmp_path / "cache"
    )
    assert [one.kind for one in found.changes[0].pushes] == [
        PushKind.FIRST,
        PushKind.CONTENT,
        PushKind.BASE_ONLY,
        # The resolved lines have another context, so the diff itself changed.
        PushKind.CONTENT_AND_BASE,
    ]
    assert [len(one.pushes) for one in found.changes] == [4, 1]
    assert [one.runner_minutes for one in found.trunk_runs] == [6, 6]


@pytest.mark.parametrize(
    ("started", "expected"),
    [(-3, None), (-1, 1), (10, 1), (19.4, 1), (19.9, 2), (20, 2), (25, 3), (60, 3), (100, None)],
)
def test_a_run_belongs_to_one_change_of_a_reused_branch(
    started: float, expected: int | None
) -> None:
    def at(minute: float) -> datetime:
        return START + timedelta(minutes=minute)

    changes = [
        RawChange(number, "own:work", "main", at(opened), at(closed), None, None)
        for number, opened, closed in ((1, 0, 19), (2, 20, 50), (3, 24, 61))
    ]
    run = RawRun(
        "1", "ci", Trigger.CHANGE, "head", "own:work", at(started), at(started), Result.PASSED
    )
    found = ci_load.owner(run, changes, at(1440))
    assert (None if found is None else found.number) == expected


@pytest.mark.parametrize(
    ("results", "expected"),
    [
        ((Result.FAILED, Result.SKIPPED), (4, 0)),
        ((Result.CANCELLED,), (4,)),
        ((Result.FAILED, Result.CANCELLED), (4, 4)),
    ],
)
def test_a_workflow_without_a_green_run_has_a_price(
    tmp_path: Path, results: tuple[Result, ...], expected: tuple[float, ...]
) -> None:
    server = tmp_path / "server"
    _ = subprocess.run(["git", "init", "--quiet", "--initial-branch=main", str(server)], check=True)
    _ = git(server, 0, "commit", "--quiet", "--allow-empty", "--message", "start")
    runs = [
        RawRun(
            str(at),
            "ci",
            Trigger.CHANGE,
            "head",
            "own:work",
            START,
            START + timedelta(minutes=30),
            one,
        )
        for at, one in enumerate(results)
    ]
    prices = ci_load.Prices(Recorded(server), runs)
    assert tuple(prices.of(run) for run in runs) == expected


def test_the_head_of_a_time_is_the_newest_one_before_it() -> None:
    one = change(1, 0, 50, push(0), push(20))
    assert [ci_load.head_at(one, ("a", "b"), at) for at in (0, 20, 21)] == [None, "a", "b"]


def test_a_conflict_stays_after_the_newer_change_was_rebuilt(tmp_path: Path) -> None:
    server = tmp_path / "server"
    _ = subprocess.run(["git", "init", "--quiet", "--initial-branch=main", str(server)], check=True)
    _ = git(server, 0, "commit", "--quiet", "--allow-empty", "--message", "start")
    _ = commit(server, 1, "main", "main", {"one.txt": "a\n"})
    older = commit(server, 10, "older", "main", {"one.txt": "b\n"})
    first = commit(server, 20, "newer", "main", {"one.txt": "c\n"})
    _ = git(server, 30, "switch", "--quiet", "main")
    _ = git(server, 30, "merge", "--quiet", "--no-ff", "--message", "land", "older")
    rebuilt = commit(server, 40, "newer", "main", {"one.txt": "d\n"})
    _ = git(server, 40, "update-ref", "refs/pull/2/first", first)
    repository = Repository(tmp_path / "clone.git", str(server), "main")
    heads = repository.heads(
        {
            one: (START + timedelta(minutes=at)).timestamp()
            for one, at in ((older, 11), (first, 21), (rebuilt, 41))
        }
    )
    found = [
        (change(1, 10, 30, push(11)), (older,)),
        (change(2, 20, 50, push(21), push(41)), (first, rebuilt)),
    ]
    assert ci_load.conflicts(repository, found, heads) == ((1, 2),)


def test_one_missing_head_hides_no_other_head(tmp_path: Path) -> None:
    server = tmp_path / "server"
    _ = subprocess.run(["git", "init", "--quiet", "--initial-branch=main", str(server)], check=True)
    _ = git(server, 0, "commit", "--quiet", "--allow-empty", "--message", "start")
    repository = Repository(tmp_path / "clone.git", str(server), "main")
    head = commit(server, 10, "work", "main", {"one.txt": "a\n"})
    at = (START + timedelta(minutes=11)).timestamp()
    assert set(repository.heads({"0" * 39 + "1": at, head: at})) == {head}


@pytest.mark.parametrize("direct", [True, False])
def test_a_stacked_change_lands_only_on_the_default_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, direct: bool
) -> None:
    server = tmp_path / "server"
    _ = subprocess.run(["git", "init", "--quiet", "--initial-branch=main", str(server)], check=True)
    _ = git(server, 0, "commit", "--quiet", "--allow-empty", "--message", "start")
    provider = Recorded(server)
    elsewhere = commit(server, 35, "integration", "main", {"three.txt": "a\n"})
    merged = provider.landing if direct else elsewhere

    class Stacked(Recorded):
        def __init__(self) -> None:
            self.__dict__.update(provider.__dict__)

        @override
        def changes(self, window: Window) -> Sequence[RawChange]:
            at = window.since + timedelta(minutes=10)
            return (RawChange(1, "own:work", "integration", at, at, at, merged),)

    def connect(_repository: str) -> Recorded:
        return Stacked()

    monkeypatch.setattr(ci_load, "PROVIDERS", {"test": connect})
    window = Window(START, START + timedelta(days=1))
    found = ci_load.collect("test", "owner/name", window, tmp_path / "cache")
    assert [one.landed for one in found.changes] == [10 if direct else None]


def test_the_attempts_of_a_run_count_without_the_time_between_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = {
        "id": 1,
        "path": "ci.yml",
        "head_sha": "abc",
        "head_branch": "main",
        "head_repository": {"full_name": "owner/name"},
        "conclusion": "success",
        "created_at": "2027-01-01T10:00:00Z",
        "run_attempt": 2,
        "run_started_at": "2027-01-01T20:00:00Z",
        "updated_at": "2027-01-01T20:07:00Z",
    }

    first = {"run_started_at": "2027-01-01T10:00:00Z", "updated_at": "2027-01-01T10:30:00Z"}

    def read(_host: GitHub, path: str) -> object:
        if path == "repos/owner/name":
            return {"default_branch": "main"}
        return first if path.endswith("/runs/1/attempts/1") else {"workflow_runs": [row]}

    monkeypatch.setattr(GitHub, "_get", read)
    day = datetime(2027, 1, 1, tzinfo=UTC)
    [found, *_] = GitHub("owner/name").runs(Window(day, day + timedelta(days=1)))
    assert (found.started.hour, found.ended - found.started) == (10, timedelta(minutes=37))


def test_github_tells_the_same_branch_of_two_repositories_apart() -> None:
    names = [_source({"full_name": name}, "patch-1") for name in ("one/name", "two/name")]
    assert names == ["one/name:patch-1", "two/name:patch-1"]
    assert _source(None, "patch-1") == ":patch-1"
