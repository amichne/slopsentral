"""Check each step of the lane against its nearest neighbor, then the evidence from Git and the host."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

from change_lane import (  # noqa: E402 - the script directory is not an installed package.
    Action,
    Checks,
    EvidenceError,
    Git,
    GitHub,
    Mine,
    Other,
    Published,
    Review,
    Step,
    commands,
    decide,
    observe,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

READY = Published(number=5, base="main", draft=False, checks=Checks.PASSED, state_minutes=1, review=Review.SETTLED)
DRAFT = replace(READY, draft=True, checks=Checks.NONE)
RUNNING = replace(READY, checks=Checks.PENDING)
MINE = Mine("mine", READY, conflicts_with_trunk=False, near_landing=False)


def other(branch: str, published: Published, *, conflicts: bool = False, below: bool = False, above: bool = False) -> Other:
    return Other(branch, published, conflicts, below, above)


def step(published: Published | None, *others: Other, conflict: bool = False, near: bool = False) -> Step:
    return decide(Mine("mine", published, conflict, near), others, "main", hold=15)


def at(published: Published, number: int) -> Published:
    return replace(published, number=number)


@pytest.mark.parametrize(
    ("published", "action"),
    [
        (None, Action.OPEN_DRAFT),
        (replace(DRAFT, review=Review.WAITING), Action.WAIT),
        (replace(DRAFT, review=Review.FINDINGS), Action.FIX),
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
    first, second = other("first", at(DRAFT, 1), conflicts=True), other("second", at(DRAFT, 2), conflicts=True)
    assert step(None, first, second).base == "second"
    assert step(None, other("first", at(DRAFT, 1))).base == "main"


def test_a_newer_conflicting_change_does_not_move_me() -> None:
    assert step(READY, other("newer", at(DRAFT, 6), conflicts=True)).action is Action.LAND


def test_an_upper_change_is_rebased_once_after_the_lower_one_is_ready() -> None:
    assert step(DRAFT, other("low", at(DRAFT, 1), conflicts=True)).action is Action.WAIT
    found = step(DRAFT, other("low", at(RUNNING, 1), conflicts=True))
    assert (found.action, found.base, found.retarget) == (Action.REBASE, "low", True)
    assert step(replace(DRAFT, base="low"), other("low", at(RUNNING, 1), below=True)).action is Action.MARK_READY


def test_a_moved_base_moves_me_only_for_a_conflict_or_a_near_landing() -> None:
    assert step(READY).action is Action.LAND
    assert step(READY, conflict=True).action is Action.REBASE
    assert step(READY, near=True).action is Action.REBASE


def test_a_green_stack_lands_from_its_top() -> None:
    low, top = at(READY, 1), replace(READY, base="low")
    assert step(top, other("low", low, below=True)).action is Action.LAND
    assert step(top, other("low", replace(low, checks=Checks.PENDING), below=True)).action is Action.WAIT


@pytest.mark.parametrize(("checks", "minutes", "action"), [(Checks.PENDING, 1, Action.WAIT), (Checks.PASSED, 15, Action.WAIT), (Checks.PASSED, 16, Action.LAND), (Checks.FAILED, 1, Action.LAND)])
def test_the_bottom_waits_for_the_change_above_it(checks: Checks, minutes: float, action: Action) -> None:
    above = replace(READY, number=6, base="mine", checks=checks, state_minutes=minutes)
    assert step(READY, other("above", above, above=True)).action is action


def test_a_middle_layer_adds_a_run_only_while_the_bottom_is_fresh() -> None:
    mine, above = replace(READY, base="low"), other("above", replace(RUNNING, number=6, base="mine"), above=True)
    assert step(mine, other("low", replace(READY, number=1, state_minutes=15), below=True), above).action is Action.WAIT
    assert step(mine, other("low", replace(READY, number=1, state_minutes=16), below=True), above).action is Action.LAND


def test_a_final_draft_joins_a_change_whose_checks_just_started() -> None:
    near = other("near", at(RUNNING, 1))
    found = step(DRAFT, near)
    assert (found.action, found.base, found.ready) == (Action.REBASE, "near", True)
    assert commands(found, "origin")[-2:] == ["gh pr edit 5 --base near", "gh pr ready 5"]
    assert step(DRAFT, other("near", replace(RUNNING, number=1, state_minutes=16))).action is Action.MARK_READY
    assert step(DRAFT, near, other("top", replace(RUNNING, number=2, base="near", state_minutes=16))).action is Action.MARK_READY


def test_two_changes_never_stand_on_each_other() -> None:
    above = other("above", replace(RUNNING, number=1, base="mine"), conflicts=True)
    higher = other("higher", replace(RUNNING, number=2, base="above"))
    assert step(DRAFT, above, higher).base == "main"


# Git and the host


def git(directory: Path, *arguments: str) -> str:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false")
    return subprocess.run(["git", "-C", str(directory), *identity, *arguments], check=True, capture_output=True, text=True).stdout.strip()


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
    for number, (branch, files) in enumerate((("first", {"api/route.txt": "first\n"}), ("apart", {"web/page.txt": "apart\n"}), ("mine", {"api/route.txt": "mine\n"})), 1):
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


NOW = datetime.now(UTC)


def github(mine: Path, *, opened: Sequence[int], review: Sequence[object] = (), comments: Sequence[object] = ()) -> GitHub:
    names = {1: "first", 2: "apart", 3: "mine"}
    root = "repos/owner/name"

    def pull(number: int) -> object:
        head = {"ref": names[number], "sha": git(mine, "rev-parse", f"origin/{names[number]}")}
        return {"number": number, "head": head, "base": {"ref": "main"}, "draft": False, "created_at": (NOW - timedelta(hours=1)).isoformat(), "user": {"login": "author"}}

    def read(path: str) -> object:
        where = path.split("per_page")[0].rstrip("?&")
        if where == f"{root}/pulls?state=open":
            return [pull(number) for number in opened]
        if where == f"{root}/pulls?state=closed&head=owner:mine":
            return [{"merged_at": "2027-01-01T00:00:00Z"}]
        if where.endswith("check-runs?check_name=gate"):
            run = {"status": "completed", "conclusion": "success", "started_at": (NOW - timedelta(minutes=30)).isoformat(), "completed_at": (NOW - timedelta(minutes=10)).isoformat()}
            return {"check_runs": [run]}
        return list(review if where.endswith("/reviews") else comments)

    return GitHub("owner/name", "gate", read)


def test_evidence_from_git_gives_the_order(checkout: Path) -> None:
    seen = observe(Git(checkout), github(checkout, opened=[1, 2, 3]), "mine", "origin", "main", quiet=0, now=NOW)
    assert seen is not None
    mine, others = seen
    assert {one.branch: one.conflicts_with_mine for one in others} == {"first": True, "apart": False}
    assert mine.published is not None
    assert (mine.published.review, mine.published.checks) == (Review.SETTLED, Checks.PASSED)
    assert decide(mine, others, "main", hold=15).base == "first"


def test_a_finding_is_open_until_the_author_answers(checkout: Path) -> None:
    def comment(identity: int, login: str, reply: int | None) -> object:
        return {"id": identity, "user": {"login": login}, "created_at": (NOW + timedelta(minutes=identity)).isoformat(), "in_reply_to_id": reply}

    def review(*comments: object) -> Review:
        seen = observe(Git(checkout), github(checkout, opened=[3], comments=comments), "mine", "origin", "main", quiet=20, now=NOW)
        assert seen is not None
        assert seen[0].published is not None
        return seen[0].published.review

    assert review() is Review.WAITING
    assert review(comment(1, "reviewer", None)) is Review.FINDINGS
    assert review(comment(1, "reviewer", None), comment(2, "author", 1)) is Review.WAITING


def test_a_landed_branch_has_no_step(checkout: Path) -> None:
    assert observe(Git(checkout), github(checkout, opened=[1]), "mine", "origin", "main", quiet=20, now=NOW) is None


def test_a_missing_reference_is_missing_evidence(checkout: Path) -> None:
    with pytest.raises(EvidenceError):
        Git(checkout).fetch("origin", ["refs/heads/absent"])
