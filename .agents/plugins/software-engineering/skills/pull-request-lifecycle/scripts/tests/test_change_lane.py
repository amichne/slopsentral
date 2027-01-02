"""Check each step of the lane against its nearest neighbor, then the evidence from Git and the host."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

from change_lane import (  # noqa: E402 - the script directory is not an installed package.
    Action,
    CheckedTree,
    Checks,
    EvidenceError,
    Git,
    GitHub,
    Lane,
    Mine,
    Open,
    Other,
    Published,
    Review,
    Step,
    commands,
    decide,
    observe,
    report,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

READY = Published(
    number=5,
    base="main",
    draft=False,
    checks=Checks.PASSED,
    state_minutes=1,
    run_minutes=20,
    review=Review.SETTLED,
)
DRAFT = replace(READY, draft=True, checks=Checks.NONE)
RUNNING = replace(READY, checks=Checks.PENDING)


type Relation = Literal["conflicts", "below", "above", "near"]


def other(branch: str, published: Published, *relations: Relation) -> Other:
    return Other(
        branch,
        published,
        conflicts_with_mine="conflicts" in relations,
        in_mine="below" in relations,
        holds_mine="above" in relations,
        near_mine="near" in relations,
    )


def step(
    published: Published | None,
    *others: Other,
    conflict: bool = False,
    near: bool = False,
    tested: CheckedTree = CheckedTree.MERGE,
) -> Step:
    mine = Mine("mine", published, conflict, ("a landing",), near, tested, "abc")
    return decide(mine, others, "main", hold=15)


def at(published: Published, number: int) -> Published:
    return replace(published, number=number)


@pytest.mark.parametrize(
    ("published", "action"),
    [
        (None, Action.OPEN_DRAFT),
        (replace(DRAFT, review=Review.WAITING), Action.WAIT),
        (replace(DRAFT, review=Review.FINDINGS), Action.FIX),
        (replace(DRAFT, review=Review.RE_REVIEW), Action.WAIT),
        (replace(READY, review=Review.RE_REVIEW), Action.WAIT),
        (replace(READY, review=Review.WAITING), Action.WAIT),
        (DRAFT, Action.MARK_READY),
        (RUNNING, Action.WAIT),
        (replace(READY, checks=Checks.NONE), Action.WAIT),
        (replace(READY, checks=Checks.FAILED), Action.FIX),
        (READY, Action.LAND),
    ],
)
def test_a_change_that_stands_alone(published: Published | None, action: Action) -> None:
    assert step(published).action is action


def test_a_fix_of_a_ready_change_starts_no_run_for_each_push() -> None:
    assert step(replace(READY, review=Review.FINDINGS)).undo_ready
    assert not step(replace(DRAFT, review=Review.FINDINGS)).undo_ready


def test_a_conflict_sets_the_base_to_the_newest_older_change() -> None:
    first, second = (
        other("first", at(DRAFT, 1), "conflicts"),
        other("second", at(DRAFT, 2), "conflicts"),
    )
    assert step(None, first, second).base == "second"
    assert step(None, other("first", at(DRAFT, 1))).base == "main"


def test_a_newer_conflicting_change_does_not_move_me() -> None:
    assert step(READY, other("newer", at(DRAFT, 6), "conflicts")).action is Action.LAND


def test_an_upper_change_is_rebased_once_after_the_lower_one_is_ready() -> None:
    assert step(DRAFT, other("low", at(DRAFT, 1), "conflicts")).action is Action.WAIT
    found = step(DRAFT, other("low", at(RUNNING, 1), "conflicts"))
    assert (found.action, found.base, found.retarget) == (Action.REBASE, "low", True)
    assert (
        step(replace(DRAFT, base="low"), other("low", at(RUNNING, 1), "below")).action
        is Action.MARK_READY
    )


def test_a_moved_base_moves_me_only_for_a_conflict_or_a_near_landing() -> None:
    assert step(READY).action is Action.LAND
    assert step(READY, conflict=True).action is Action.REBASE
    assert step(READY, near=True).action is Action.REBASE


def test_a_green_stack_lands_from_its_top() -> None:
    low, top = at(READY, 1), replace(READY, base="low")
    assert step(top, other("low", low, "below")).action is Action.LAND
    assert (
        step(top, other("low", replace(low, checks=Checks.PENDING), "below")).action is Action.WAIT
    )


@pytest.mark.parametrize(
    ("checks", "minutes", "action"),
    [
        (Checks.PENDING, 5, Action.WAIT),
        (Checks.PENDING, 4, Action.LAND),
        (Checks.PASSED, 15, Action.WAIT),
        (Checks.PASSED, 16, Action.LAND),
        (Checks.FAILED, 1, Action.LAND),
    ],
)
def test_the_bottom_waits_for_a_layer_that_is_green_within_the_hold_time(
    checks: Checks, minutes: float, action: Action
) -> None:
    above = replace(READY, number=6, base="mine", checks=checks, state_minutes=minutes)
    assert step(READY, other("above", above, "above")).action is action


def test_every_layer_agrees_on_the_top_layer() -> None:
    def third(minutes: float) -> Other:
        return other(
            "third", replace(RUNNING, number=7, base="second", state_minutes=minutes), "above"
        )

    # The second layer has waited longer than the hold time, for the third one.
    second = replace(READY, number=6, base="mine", state_minutes=16)
    assert step(READY, other("second", second, "above"), third(5)).action is Action.WAIT
    assert step(READY, other("second", second, "above"), third(4)).action is Action.LAND
    middle = replace(READY, base="first")
    first = other("first", replace(READY, number=1, state_minutes=30), "below")
    assert (
        step(
            middle, first, replace(third(5), published=replace(third(5).published, base="mine"))
        ).action
        is Action.WAIT
    )
    assert (
        step(
            middle, first, replace(third(4), published=replace(third(4).published, base="mine"))
        ).action
        is Action.LAND
    )


def test_a_stack_lands_by_its_own_command_with_every_layer_named() -> None:
    bottom = other("bottom", at(READY, 1), "below")
    middle = other("middle", replace(READY, number=3, base="bottom"), "below")
    found = step(replace(READY, base="middle"), middle, bottom)
    assert found.below == (1, 3)
    assert commands(found, "origin") == [
        "gh stack link --base main 1 3 5",
        "gh stack merge 5",
    ]
    assert commands(step(READY), "origin") == ["gh pr merge 5 --squash --match-head-commit abc"]


@pytest.mark.parametrize(
    "bottom",
    [
        other("bottom", replace(READY, number=1, checks=Checks.FAILED), "below"),
        other("bottom", replace(READY, number=1, draft=True), "below"),
        other("bottom", replace(READY, number=1, review=Review.FINDINGS), "below"),
        other("bottom", replace(READY, number=1, review=Review.WAITING), "below"),
        # The bottom layer moved after the middle one stood on it.
        other("bottom", at(READY, 1)),
        other("bottom", replace(READY, number=1, base="gone"), "below"),
    ],
)
def test_a_stack_waits_for_every_layer(bottom: Other) -> None:
    middle = other("middle", replace(READY, number=3, base="bottom"), "below")
    assert step(replace(READY, base="middle"), middle, bottom).action is Action.WAIT


def test_the_lower_number_lands_first_in_one_directory() -> None:
    assert step(READY, other("low", at(READY, 1), "near")).action is Action.WAIT
    assert step(READY, other("low", at(RUNNING, 1), "near")).action is Action.WAIT
    assert step(READY, other("low", at(READY, 1))).action is Action.LAND
    assert step(READY, other("low", at(DRAFT, 1), "near")).action is Action.LAND
    assert step(READY, other("high", at(READY, 6), "near")).action is Action.LAND


@pytest.mark.parametrize(
    ("published", "action"),
    [
        (replace(READY, review=Review.WAITING), Action.WAIT),
        (replace(READY, review=Review.FINDINGS), Action.LAND),
        (replace(READY, review=Review.RE_REVIEW), Action.LAND),
        (replace(READY, state_minutes=60), Action.WAIT),
        (replace(READY, state_minutes=61), Action.LAND),
        (replace(RUNNING, state_minutes=61), Action.WAIT),
    ],
)
def test_a_change_that_waits_for_a_person_holds_no_other(
    published: Published, action: Action
) -> None:
    assert step(READY, other("low", at(published, 1), "near")).action is action


def test_a_stack_and_a_change_in_one_directory_land_one_after_the_other() -> None:
    def top(bottom: int, alone: int) -> Action:
        below = other("bottom", at(READY, bottom), "below", "near")
        near = other("alone", at(READY, alone), "near")
        return step(replace(READY, number=9, base="bottom"), below, near).action

    def single(bottom: int, alone: int) -> Action:
        below = other("bottom", at(READY, bottom))
        above = other("top", replace(READY, number=9, base="bottom"), "near")
        return step(at(READY, alone), below, above).action

    assert (top(2, 1), single(2, 1)) == (Action.WAIT, Action.LAND)
    assert (top(2, 3), single(2, 3)) == (Action.LAND, Action.WAIT)


def test_a_stack_that_cannot_land_holds_no_other_change() -> None:
    bottom = other("bottom", replace(READY, number=1, checks=Checks.FAILED))
    top = other("top", replace(READY, number=2, base="bottom"), "near")
    assert step(READY, bottom, top).action is Action.LAND


def test_a_final_draft_joins_a_change_whose_checks_just_started() -> None:
    near = other("near", at(RUNNING, 1))
    found = step(DRAFT, near)
    assert (found.action, found.base, found.ready) == (Action.REBASE, "near", True)
    assert commands(found, "origin")[-2:] == ["gh pr edit 5 --base near", "gh pr ready 5"]
    assert (
        step(DRAFT, other("near", replace(RUNNING, number=1, state_minutes=16))).action
        is Action.MARK_READY
    )
    assert (
        step(
            DRAFT, near, other("top", replace(RUNNING, number=2, base="near", state_minutes=16))
        ).action
        is Action.MARK_READY
    )


def test_a_stack_that_misses_a_near_landing_is_not_enough_proof() -> None:
    assert step(DRAFT, other("near", at(RUNNING, 1)), near=True).action is Action.MARK_READY
    top, low = replace(READY, base="low"), other("low", at(READY, 1), "below")
    assert step(top, low, near=True).action is Action.WAIT


def test_the_landings_that_the_checks_miss_come_with_the_merge() -> None:
    assert step(READY).unchecked == ("a landing",)
    assert step(DRAFT).unchecked == ()


def test_two_changes_never_stand_on_each_other() -> None:
    above = other("above", replace(RUNNING, number=1, base="mine"), "conflicts")
    higher = other("higher", replace(RUNNING, number=2, base="above"))
    assert step(DRAFT, above, higher).base == "main"


# Git and the host


# One time for every commit and for the reader, so that the speed of the host changes nothing.
NOW = datetime(2027, 1, 1, 12, tzinfo=UTC)


def git(directory: Path, *arguments: str) -> str:
    moment = NOW.isoformat()
    identity = (
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "-c",
        "commit.gpgsign=false",
    )
    return subprocess.run(
        ["git", "-C", str(directory), *identity, *arguments],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_AUTHOR_DATE": moment, "GIT_COMMITTER_DATE": moment},
    ).stdout.strip()


def commit(directory: Path, branch: str, start: str, files: Mapping[str, str]) -> str:
    _ = git(directory, "switch", "--quiet", "--force-create", branch, start)
    for name, text in files.items():
        (directory / name).parent.mkdir(parents=True, exist_ok=True)
        _ = (directory / name).write_text(text)
    _ = git(directory, "add", "--all")
    _ = git(directory, "commit", "--quiet", "--message", branch)
    return git(directory, "rev-parse", "HEAD")


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    server, mine = tmp_path / "server", tmp_path / "mine"
    _ = subprocess.run(["git", "init", "--quiet", "--initial-branch=main", str(server)], check=True)
    _ = first(server)
    for number, (branch, files) in enumerate(
        (
            ("first", {"api/route.txt": "first\n"}),
            ("apart", {"web/page.txt": "apart\n"}),
            ("mine", {"api/route.txt": "mine\n"}),
        ),
        1,
    ):
        head = commit(server, branch, "main", files)
        _ = git(server, "update-ref", f"refs/pull/{number}/head", head)
    _ = git(server, "switch", "--quiet", "main")
    _ = subprocess.run(["git", "clone", "--quiet", str(server), str(mine)], check=True)
    _ = git(mine, "branch", "mine", "origin/mine")
    return mine


def first(server: Path) -> str:
    for name in ("api/route.txt", "web/page.txt"):
        (server / name).parent.mkdir(parents=True)
        _ = (server / name).write_text("one\n")
    _ = git(server, "add", "--all")
    return git(server, "commit", "--quiet", "--message", "start")


def github(
    mine: Path,
    *,
    opened: Sequence[int],
    review: Sequence[object] = (),
    comments: Sequence[object] = (),
    # The base of my change, and whether the first change is a draft.
    below: tuple[str, bool] = ("main", False),
) -> GitHub:
    server = mine.parent / "server"
    heads = {git(mine, "rev-parse", f"origin/{one}"): one for one in ("first", "apart", "mine")}
    names = {one: heads[git(server, "rev-parse", f"refs/pull/{one}/head")] for one in opened}
    root = "repos/owner/name"

    def pull(number: int) -> object:
        sha = git(mine, "rev-parse", f"origin/{names[number]}")
        head = {"ref": names[number], "sha": sha, "repo": {"full_name": "owner/name"}}
        return {
            "number": number,
            "head": head,
            "base": {"ref": below[0] if names[number] == "mine" else "main"},
            "draft": below[1] and names[number] == "first",
            "created_at": (NOW - timedelta(hours=1)).isoformat(),
            "user": {"login": "author"},
        }

    def read(path: str) -> object:
        where = path.split("per_page")[0].rstrip("?&")
        if where == f"{root}/pulls?state=open":
            return [pull(number) for number in opened]
        if where == f"{root}/pulls?state=closed&head=owner:mine":
            sha = git(mine, "rev-parse", "origin/mine")
            return [{"merged_at": "2027-01-01T00:00:00Z", "head": {"sha": sha}}]
        if where.endswith("/check-runs"):
            run = {
                "name": "the gate",
                "app": {"id": 1},
                "status": "completed",
                "conclusion": "success",
                "started_at": (NOW - timedelta(minutes=30)).isoformat(),
                "completed_at": (NOW - timedelta(minutes=10)).isoformat(),
                "check_suite": {"id": 1},
            }
            return {"check_runs": [run]}
        if where.endswith("/check-suites"):
            suites = [(1, NOW - timedelta(minutes=30)), (2, NOW - timedelta(minutes=60))]
            return {
                "check_suites": [{"id": one, "created_at": at.isoformat()} for one, at in suites]
            }
        if where.startswith(f"{root}/activity") or where.endswith("/statuses"):
            return list[object]()
        return list(review if where.endswith("/reviews") else comments)

    return GitHub("owner/name", ["the gate"], read)


def test_evidence_from_git_gives_the_order(checkout: Path) -> None:
    seen = observe(
        Git(checkout),
        github(checkout, opened=[1, 2, 3]),
        Lane("mine", "origin", "main", 20, CheckedTree.MERGE),
        NOW + timedelta(minutes=30),
    )
    assert seen is not None
    mine, others = seen
    # The only commit of the base branch is newer than the merge that the checks test.
    assert (mine.unchecked, mine.near_landing) == (("start",), True)
    assert {one.branch: one.near_mine for one in others} == {"first": True, "apart": False}
    assert {one.branch: one.conflicts_with_mine for one in others} == {
        "first": True,
        "apart": False,
    }
    assert mine.published is not None
    assert (mine.published.review, mine.published.checks) == (Review.SETTLED, Checks.PASSED)
    assert decide(mine, others, "main", hold=15).base == "first"


def test_checks_of_the_head_include_only_the_landings_that_it_holds(checkout: Path) -> None:
    server = checkout.parent / "server"
    lane = Lane("mine", "origin", "main", 20, CheckedTree.HEAD)

    def unchecked() -> tuple[tuple[str, ...], bool]:
        seen = observe(Git(checkout), github(checkout, opened=[3]), lane, NOW)
        assert seen is not None
        return seen[0].unchecked, seen[0].near_landing

    assert unchecked() == ((), False)
    _ = commit(server, "main", "main", {"api/other.txt": "other\n"})
    absent = git(server, "log", "-1", "--format=%s", "main")
    assert unchecked() == ((absent,), True)


def test_a_draft_takes_a_near_landing_before_checks_of_its_head_start() -> None:
    found = step(DRAFT, near=True, tested=CheckedTree.HEAD)
    assert (found.action, found.base, found.ready) == (Action.REBASE, "main", True)
    assert step(DRAFT, near=True, tested=CheckedTree.MERGE).action is Action.MARK_READY
    assert step(READY, near=True, tested=CheckedTree.HEAD).action is Action.REBASE


@pytest.mark.parametrize(
    ("runs", "expected"),
    [
        ([("gate", "cancelled", 9), ("gate", "success", 5)], Checks.PASSED),
        ([("gate", "cancelled", 9), ("gate", "failure", 5)], Checks.FAILED),
        ([("gate", "cancelled", 9), ("gate", None, 5)], Checks.PENDING),
        ([("gate", "success", 9), ("gate", "cancelled", 5)], Checks.FAILED),
        ([("gate", "cancelled", 9), ("other", "success", 5)], Checks.FAILED),
        ([("gate", "failure", 9), ("gate", "success", 5)], Checks.FAILED),
        ([("gate", "cancelled", 9), ("gate", "cancelled", 5)], Checks.FAILED),
        ([("gate", "cancelled", 9), ("gate", "skipped", 5)], Checks.FAILED),
        ([("gate", "success", 9), ("other", "skipped", 5)], Checks.PASSED),
    ],
)
@pytest.mark.parametrize("same_workflow", [True, False])
def test_a_newer_run_replaces_only_a_cancelled_one_of_its_workflow(
    runs: Sequence[tuple[str, str | None, int]], expected: Checks, *, same_workflow: bool
) -> None:
    def read(path: str) -> object:
        if "/statuses" in path:
            return list[object]()
        if "/actions/runs" in path:
            return {
                "workflow_runs": [
                    {"check_suite_id": at, "workflow_id": 1 if same_workflow else at}
                    for _, _, at in runs
                ]
            }
        return {
            "check_runs": [
                {
                    "name": name,
                    "app": {"id": 1},
                    "check_suite": {"id": at},
                    "status": "completed" if conclusion else "in_progress",
                    "conclusion": conclusion,
                    "started_at": (NOW - timedelta(minutes=at)).isoformat(),
                    "completed_at": NOW.isoformat() if conclusion else None,
                }
                for name, conclusion, at in runs
            ]
        }

    found = GitHub("owner/name", sorted({name for name, _, _ in runs}), read).checks("head").checks
    replaced = any(conclusion == "cancelled" for _, conclusion, _ in runs) and not same_workflow
    alone = Checks.PENDING if any(one is None for _, one, _ in runs) else Checks.FAILED
    assert found is (alone if replaced else expected)


def test_a_failed_check_is_not_hidden_by_one_that_never_reports() -> None:
    def read(path: str) -> object:
        if "/statuses" in path:
            return list[object]()
        ended = {
            "status": "completed",
            "started_at": NOW.isoformat(),
            "completed_at": NOW.isoformat(),
        }
        slow = {"status": "in_progress", "conclusion": None, "started_at": NOW.isoformat()}
        return {
            "check_runs": [
                {"name": "prose", "conclusion": "failure", **ended},
                {"name": "slow", **slow},
            ]
        }

    def found(*names: str) -> tuple[Checks, tuple[str, ...]]:
        state = GitHub("owner/name", names, read).checks("head")
        return state.checks, state.missing

    assert found("prose", "tests") == (Checks.FAILED, ("tests",))
    assert found("prose", "slow") == (Checks.PENDING, ())
    assert found("slow", "tests") == (Checks.PENDING, ("tests",))


def test_a_cancelled_run_waits_while_another_check_is_missing() -> None:
    def read(path: str) -> object:
        if "/statuses" in path:
            return list[object]()
        if "/actions/runs" in path:
            return {"workflow_runs": list[object]()}
        run = {
            "name": "build",
            "app": {"id": 1},
            "check_suite": {"id": 1},
            "status": "completed",
            "conclusion": "cancelled",
            "started_at": NOW.isoformat(),
            "completed_at": NOW.isoformat(),
        }
        return {"check_runs": [run]}

    def found(*names: str) -> Checks:
        return GitHub("owner/name", names, read).checks("head").checks

    assert (found("build", "gate"), found("build")) == (Checks.PENDING, Checks.FAILED)


def test_a_wait_names_the_checks_that_never_reported() -> None:
    waiting = replace(READY, checks=Checks.PENDING, missing=("tests",))
    found = step(waiting)
    assert found.action is Action.WAIT
    assert found.reason.endswith("these never reported: tests")


def test_a_review_is_read_when_my_stack_gives_my_change_a_later_place(checkout: Path) -> None:
    finding = {
        "id": 1,
        "user": {"login": "reviewer"},
        "created_at": (NOW + timedelta(minutes=1)).isoformat(),
        "in_reply_to_id": None,
    }
    # My change is number 1. It stands on number 3, so the near change with number 2 comes first.
    for number, branch in enumerate(("mine", "first", "apart"), 1):
        head = git(checkout, "rev-parse", f"origin/{branch}")
        _ = git(checkout.parent / "server", "update-ref", f"refs/pull/{number}/head", head)
    host = github(checkout, opened=[1, 2, 3], comments=[finding], below=("apart", False))
    seen = observe(Git(checkout), host, Lane("mine", "origin", "main", 20, CheckedTree.HEAD), NOW)
    assert seen is not None
    assert {one.branch: one.published.review for one in seen[1]}["first"] is Review.FINDINGS


def test_a_change_is_green_only_after_every_named_check_reported() -> None:
    def read(path: str) -> object:
        if "/statuses" in path:
            return list[object]()
        run = {
            "name": "prose",
            "status": "completed",
            "conclusion": "success",
            "started_at": NOW.isoformat(),
            "completed_at": NOW.isoformat(),
        }
        return {"check_runs": [run]}

    def checks(*names: str) -> Checks:
        return GitHub("owner/name", names, read).checks("head").checks

    assert (checks("prose"), checks("prose", "tests"), checks("tests")) == (
        Checks.PASSED,
        Checks.PENDING,
        Checks.NONE,
    )


@pytest.mark.parametrize(
    ("states", "expected"),
    [
        (["success", "pending"], Checks.PASSED),
        (["pending"], Checks.PENDING),
        (["pending", "success"], Checks.PENDING),
        (["error", "success"], Checks.FAILED),
        ([], Checks.NONE),
    ],
)
def test_commit_statuses_are_checks_too(states: Sequence[str], expected: Checks) -> None:
    def read(path: str) -> object:
        if "/statuses" not in path:
            return {"check_runs": list[object](), "check_suites": list[object]()}
        # GitHub gives the newest status first.
        named = [
            {
                "context": "ci/build",
                "state": state,
                "created_at": (NOW - timedelta(minutes=at)).isoformat(),
            }
            for at, state in enumerate(states)
        ]
        other = {"context": "other", "state": "failure", "created_at": NOW.isoformat()}
        return [*named, other]

    host = GitHub("owner/name", ["ci/build"], read)
    found = host.checks("head")
    assert found.checks is expected
    first = NOW - timedelta(minutes=len(states) - 1) if states else None
    assert (found.started, host.requested("head")) == (first, first)


@pytest.mark.parametrize(
    ("below", "draft", "expected"),
    [
        ("first", True, Review.FINDINGS),
        ("main", False, Review.FINDINGS),
        ("main", True, Review.WAITING),
    ],
)
def test_the_review_of_each_change_that_can_hold_mine_is_read(
    checkout: Path, below: str, *, draft: bool, expected: Review
) -> None:
    finding = {
        "id": 1,
        "user": {"login": "reviewer"},
        "created_at": (NOW + timedelta(minutes=1)).isoformat(),
        "in_reply_to_id": None,
    }
    host = github(checkout, opened=[1, 2, 3], comments=[finding], below=(below, draft))
    seen = observe(Git(checkout), host, Lane("mine", "origin", "main", 20, CheckedTree.HEAD), NOW)
    assert seen is not None
    # The second change touches another directory, so its review decides nothing.
    assert [other.published.review for other in seen[1]] == [expected, Review.WAITING]


def test_the_quiet_period_starts_at_the_push_of_an_old_commit(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    later = NOW + timedelta(minutes=30)

    def review() -> Review:
        host = github(checkout, opened=[3])
        seen = observe(
            Git(checkout), host, Lane("mine", "origin", "main", 20, CheckedTree.HEAD), later
        )
        assert seen is not None
        assert seen[0].published is not None
        return seen[0].published.review

    assert review() is Review.SETTLED

    def recent(_host: GitHub, _one: Open, now: datetime) -> datetime:
        return now - timedelta(minutes=5)

    monkeypatch.setattr(GitHub, "pushed", recent)
    assert review() is Review.WAITING


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        ([{"after": "head", "timestamp": "2027-01-01T11:00:00Z"}], NOW - timedelta(hours=1)),
        # The record does not have the newest push yet.
        ([{"after": "older", "timestamp": "2027-01-01T11:00:00Z"}], NOW),
        ([], None),
    ],
)
def test_the_host_records_when_a_head_arrived(
    record: Sequence[object], expected: datetime | None
) -> None:
    def read(path: str) -> object:
        assert path == "repos/owner/name/activity?ref=refs/heads/topic/one&per_page=1"
        return list(record)

    one = Open(1, "topic/one", "main", "head", draft=False, opened=NOW, author="author")
    assert GitHub("owner/name", [], read).pushed(one, NOW) == expected


def test_a_finding_is_open_until_the_author_answers(checkout: Path) -> None:
    def comment(identity: int, login: str, reply: int | None) -> object:
        return {
            "id": identity,
            "user": {"login": login},
            "created_at": (NOW + timedelta(minutes=identity)).isoformat(),
            "in_reply_to_id": reply,
        }

    def review(*comments: object) -> Review:
        seen = observe(
            Git(checkout),
            github(checkout, opened=[3], comments=comments),
            Lane("mine", "origin", "main", 20, CheckedTree.HEAD),
            NOW,
        )
        assert seen is not None
        assert seen[0].published is not None
        return seen[0].published.review

    assert review() is Review.WAITING
    assert review(comment(1, "reviewer", None)) is Review.FINDINGS
    assert review(comment(1, "reviewer", None), comment(2, "author", 1)) is Review.WAITING
    # A push does not say which finding it corrects.
    assert review(comment(-60, "reviewer", None)) is Review.FINDINGS
    # A reviewer can use the account of the author.
    assert review(comment(1, "author", None)) is Review.FINDINGS
    assert review(comment(1, "author", None), comment(2, "author", 1)) is Review.WAITING
    assert (
        review(comment(1, "reviewer", None), comment(2, "author", 1), comment(3, "reviewer", 1))
        is Review.FINDINGS
    )


def test_a_change_request_waits_for_its_reviewer_after_the_author_acts(checkout: Path) -> None:
    def asked(minute: int, state: str = "CHANGES_REQUESTED") -> object:
        return {
            "id": 7,
            "user": {"login": "reviewer"},
            "state": state,
            "submitted_at": (NOW + timedelta(minutes=minute)).isoformat(),
            "commit_id": "an older head",
        }

    def comment(identity: int, login: str, reply: int | None) -> object:
        return {
            "id": identity,
            "user": {"login": login},
            "created_at": (NOW + timedelta(minutes=identity)).isoformat(),
            "in_reply_to_id": reply,
            "pull_request_review_id": 7,
        }

    def review(reviews: Sequence[object], *comments: object) -> Review:
        seen = observe(
            Git(checkout),
            github(checkout, opened=[3], review=reviews, comments=comments),
            Lane("mine", "origin", "main", 20, CheckedTree.HEAD),
            # Long after the quiet period, which must not settle a change request.
            NOW + timedelta(hours=5),
        )
        assert seen is not None
        assert seen[0].published is not None
        return seen[0].published.review

    assert review([asked(5)]) is Review.FINDINGS
    # The push came after the request.
    assert review([asked(-600)]) is Review.RE_REVIEW
    assert review([asked(1)], comment(1, "reviewer", None)) is Review.FINDINGS
    answered = (comment(1, "reviewer", None), comment(2, "author", 1))
    assert review([asked(1)], *answered) is Review.RE_REVIEW
    assert review([asked(-600), asked(5, "APPROVED")]) is Review.SETTLED


def rebase_step(checkout: Path, base: str) -> list[subprocess.CompletedProcess[str]]:
    """Run the printed commands in the checkout of my branch."""
    found = Step(Action.REBASE, "", base, 5, rebase=True)
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid")
    return [
        subprocess.run(
            ["git", "-C", str(checkout), *identity, *line.split()[1:]],
            capture_output=True,
            text=True,
            check=False,
        )
        for line in commands(found, "origin")
    ]


def test_a_rebase_never_removes_a_commit_that_this_checkout_did_not_hold(checkout: Path) -> None:
    server = checkout.parent / "server"
    _ = git(checkout, "switch", "--quiet", "mine")
    _ = commit(server, "main", "main", {"web/new.txt": "landed\n"})
    _ = git(server, "switch", "--quiet", "--detach")
    assert [one.returncode for one in rebase_step(checkout, "main")] == [0, 0, 0]
    accepted = commit(server, "mine", "mine", {"api/suggestion.txt": "accepted\n"})
    _ = commit(server, "main", "main", {"web/newer.txt": "landed\n"})
    _ = git(server, "switch", "--quiet", "--detach")
    assert [one.returncode for one in rebase_step(checkout, "main")] == [0, 0, 1]
    assert git(server, "rev-parse", "mine") == accepted


def test_a_commit_that_moved_from_the_base_to_my_branch_stays(checkout: Path) -> None:
    server = checkout.parent / "server"
    kept = git(server, "rev-parse", "first")
    moved = commit(server, "first", "first", {"api/moved.txt": "moved\n"})
    _ = git(checkout, "fetch", "--quiet", "origin")
    _ = git(checkout, "switch", "--quiet", "--force-create", "mine", moved)
    _ = git(checkout, "push", "--quiet", "--force", "--set-upstream", "origin", "mine")
    _ = commit(server, "first", kept, {"api/fix.txt": "fix\n"})
    _ = git(server, "switch", "--quiet", "main")
    assert [one.returncode for one in rebase_step(checkout, "first")] == [0, 0, 0]
    assert git(checkout, "log", "--format=%s", "--name-only", "origin/first..HEAD").split() == [
        "first",
        "api/moved.txt",
    ]
    assert "git log origin/first..HEAD" in str(
        report(Step(Action.REBASE, "", "first", 5, rebase=True), "origin")["before"]
    )


def test_a_rename_touches_the_old_directory(checkout: Path) -> None:
    since = git(checkout, "rev-parse", "origin/main")
    _ = git(checkout, "switch", "--quiet", "--create", "move", since)
    _ = git(checkout, "mv", "api/route.txt", "route.txt")
    _ = git(checkout, "commit", "--quiet", "--message", "move")
    assert Git(checkout).directories(since, "move") == {"api", "."}
    assert Git(checkout).landed_directories("move", NOW - timedelta(hours=1)) >= {"api", "."}


def test_a_landed_branch_has_no_step(checkout: Path) -> None:
    assert (
        observe(
            Git(checkout),
            github(checkout, opened=[1]),
            Lane("mine", "origin", "main", 20, CheckedTree.HEAD),
            NOW,
        )
        is None
    )


def test_a_branch_with_new_work_after_its_landing_still_has_a_step(checkout: Path) -> None:
    def seen() -> object:
        host, lane = (
            github(checkout, opened=[1]),
            Lane("mine", "origin", "main", 20, CheckedTree.HEAD),
        )
        return observe(Git(checkout), host, lane, NOW)

    _ = commit(checkout, "mine", "mine", {"web/more.txt": "more\n"})
    assert seen() is not None
    _ = git(checkout, "switch", "--quiet", "--detach")
    _ = git(checkout, "branch", "--quiet", "--delete", "--force", "mine")
    assert seen() is None


def test_a_change_of_a_fork_is_not_mine() -> None:
    def read(_path: str) -> object:
        return [{"number": 3, "head": {"ref": "mine", "repo": {"full_name": "fork/name"}}}]

    assert GitHub("owner/name", [], read).opened() == []


def test_a_missing_reference_is_missing_evidence(checkout: Path) -> None:
    with pytest.raises(EvidenceError):
        Git(checkout).fetch("origin", ["refs/heads/absent"])
