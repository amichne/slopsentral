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
"""Name the next step for one branch, so that concurrent changes share one order without messages.

Each worker runs this command for its own branch. All of them read the same open changes and get the
same order, so no worker needs to ask another one. The command reads and prints. It never pushes,
merges or edits.

The rule, in order of effect:
- A change stays a draft until its review round is over. One CI run then covers the whole round.
  This saves runner time only when CI does not run for drafts.
- A change stands on the newest older open change that conflicts with it, and is rebased onto it once,
  after that change has left the draft state. Changes without a conflict never wait for each other.
- A green head stays as it is when the base branch moves, unless a landing that its checks do not
  include touched a directory that the change touches. `--tested` says what the checks include.
- A change that becomes ready soon after another one stands on it, although they do not conflict. Its
  run has not started, so this costs nothing, and both land with one run on the base branch.
- A stack whose layers are green lands from its top layer, as one unit. A green layer waits for the next
  one only while that one will be green within the hold time.
- Of two ready changes in one directory, the lower number lands first. The other one is checked again.
  A stack has the number of its bottom layer here.

Exit codes: 0 = a step; 2 = the evidence is missing or the arguments are wrong.

It does NOT establish that the merge is authorized or that every required check passed. A landing in
another directory can break the change. LAND lists the landings that the checks do not include as
`unchecked`. Compare them with the change before the merge. It does not read a review without a thread
or a comment in the conversation: read those too. Use merge_verdict.py directly before a merge.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Never, Protocol, TypeGuard, assert_never, override
from urllib.parse import quote

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

PAGE = 100
REQUESTS = 8
COMMAND_SECONDS = 120
POLL_SECONDS = 60
CONFLICT_EXIT = 1
# A change that stays green for longer has no active worker. It then holds no other change.
IDLE_MINUTES = 60.0


UNCHECKED = "Your checks do not include these landings. If your change uses what one of them changed, rebase onto the base branch and push before you merge."

REBASED = "After the rebase, compare `git log {base}..HEAD` with your own commits. Remove a commit that the change below removed, before you push."


class Checks(StrEnum):
    NONE = "NONE"
    PENDING = "PENDING"
    PASSED = "PASSED"
    FAILED = "FAILED"


class Review(StrEnum):
    """`SETTLED` means approved, or no push and no open finding for the quiet period.

    `RE_REVIEW` means that the author acted on a change request, and its reviewer did not look again.
    """

    WAITING = "WAITING"
    FINDINGS = "FINDINGS"
    RE_REVIEW = "RE_REVIEW"
    SETTLED = "SETTLED"


class Action(StrEnum):
    OPEN_DRAFT = "OPEN_DRAFT"
    FIX = "FIX"
    REBASE = "REBASE"
    MARK_READY = "MARK_READY"
    WAIT = "WAIT"
    LAND = "LAND"
    DONE = "DONE"


class CheckedTree(StrEnum):
    """What the checks of a change test."""

    # The change alone. A landing that it does not hold is never in its checks.
    HEAD = "head"
    # The change merged into its base, as that base was when the checks were requested.
    MERGE = "merge"


@dataclass(frozen=True, slots=True)
class Published:
    """What the host knows about an open change. A lower number opened earlier."""

    number: int
    base: str
    draft: bool
    checks: Checks
    # Minutes since the checks started while they run, and since they finished after that.
    state_minutes: float
    # How long the finished checks took.
    run_minutes: float
    review: Review
    # The named checks that never reported for this head.
    missing: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Other:
    """An open change of another worker, compared with mine in Git."""

    branch: str
    published: Published
    conflicts_with_mine: bool
    in_mine: bool
    holds_mine: bool
    # It touches a directory that I touch.
    near_mine: bool


@dataclass(frozen=True, slots=True)
class Mine:
    branch: str
    published: Published | None
    conflicts_with_trunk: bool
    # The titles of the landings that my checks do not include. Checks of the merge into the base branch include
    # every landing before their request. All other checks include only the landings in my own history.
    unchecked: tuple[str, ...]
    # One of them touched a directory that I touch.
    near_landing: bool
    tested: CheckedTree
    # The commit that the evidence describes.
    head: str


@dataclass(frozen=True, slots=True)
class Step:
    action: Action
    reason: str
    # The branch to stand on. It is the base branch of the repository for a change that stands alone.
    base: str
    number: int | None = None
    rebase: bool = False
    undo_ready: bool = False
    retarget: bool = False
    # Mark the change ready in the same step, after the push.
    ready: bool = False
    # Landings that the checks do not include. Only a reader can say whether the change depends on one.
    unchecked: tuple[str, ...] = ()
    # The open changes below this one, from the bottom. They land together with it.
    below: tuple[int, ...] = ()
    # The only commit that may land in this step.
    head: str | None = None


def below_or_beside(branch: str, others: Sequence[Other]) -> list[Other]:
    """The open changes that do not stand on this branch. Two changes must never stand on each other."""
    above = {branch}
    while more := {other.branch for other in others if other.published.base in above} - above:
        above |= more
    return [other for other in others if other.branch not in above]


def parent_of(mine: Mine, others: Sequence[Other]) -> Other | None:
    """The open change below mine: its recorded base, or the newest older change that conflicts."""
    one = mine.published
    recorded = [other for other in others if one is not None and other.branch == one.base]
    if recorded:
        return recorded[0]
    older = [
        other for other in below_or_beside(mine.branch, others)
        if other.conflicts_with_mine and not other.holds_mine and (one is None or other.published.number < one.number)
    ]  # fmt: skip
    return max(older, key=lambda other: other.published.number, default=None)


@dataclass(frozen=True, slots=True)
class Place:
    """Where my change must stand, and how every other open change relates to it."""

    mine: Mine
    parent: Other | None
    others: Sequence[Other]
    trunk: str
    hold: float

    @property
    def base(self) -> str:
        return self.trunk if self.parent is None else self.parent.branch

    @property
    def behind(self) -> bool:
        """The change conflicts with its base branch, or does not hold the change below it."""
        return self.mine.conflicts_with_trunk if self.parent is None else not self.parent.in_mine


def decide(mine: Mine, others: Sequence[Other], trunk: str, hold: float) -> Step:
    """The next step for my branch. A pure function of what every worker can read."""
    place = Place(mine, parent_of(mine, others), others, trunk, hold)
    one = mine.published
    if one is None:
        why = "conflicts with that open change" if place.parent else "conflicts with no open change"
        # A rebase onto a draft would repeat when the draft changes, so it waits.
        alone = place.parent is None and place.behind
        return Step(Action.OPEN_DRAFT, f"stand on {place.base}: it {why}", place.base, rebase=alone)
    if one.review is Review.FINDINGS:
        return _fix(
            one,
            place,
            "correct every review finding in one push, and answer each one in its thread",
        )
    if one.checks is Checks.FAILED:
        return _fix(one, place, "the checks failed; fix the cause in one push")
    if one.review is Review.RE_REVIEW:
        return _wait(one, place, "a reviewer asked for changes; ask that reviewer to look again")
    return _draft(one, place) if one.draft else _ready(one, place)


def _fix(one: Published, place: Place, reason: str) -> Step:
    return Step(Action.FIX, reason, place.base, one.number, undo_ready=not one.draft)


def _wait(one: Published, place: Place, reason: str) -> Step:
    return Step(Action.WAIT, reason, place.base, one.number)


def _rebase(one: Published, place: Place) -> Step:
    """Stand on the change below once, after its content is final."""
    if place.parent is not None and place.parent.published.draft:
        return _wait(one, place, f"{place.base} is a draft and can still change; rebase after that")
    reason, retarget = f"stand on the current {place.base}", one.base != place.base
    return Step(Action.REBASE, reason, place.base, one.number, rebase=True, retarget=retarget)


def chain(top: Other | None, others: Sequence[Other]) -> tuple[Other, ...]:
    """The layers from the bottom one up to this one."""
    if top is None:
        return ()
    rest = [other for other in others if other.branch != top.branch]
    under = next((other for other in rest if other.branch == top.published.base), None)
    return (*chain(under, rest), top)


def blocked(place: Place) -> str | None:
    """Why the layers below this change cannot land with it. The host merges all of them or none."""
    layers = chain(place.parent, place.others)
    for other in layers:
        one = other.published
        if one.draft or one.checks is not Checks.PASSED:
            return f"{other.branch} is below this change and is not green"
        if one.review is not Review.SETTLED:
            return f"{other.branch} is below this change and its review is not over"
        if not other.in_mine:
            return (
                f"{other.branch} is below this change and moved; the layer above it rebases first"
            )
    if layers and layers[0].published.base != place.trunk:
        return f"{layers[0].published.base} is below this change and has no open change"
    return None


def _draft(one: Published, place: Place) -> Step:
    if one.review is Review.WAITING:
        return _wait(one, place, "the review round is not over")
    if place.behind or one.base != place.base:
        return _rebase(one, place)
    if place.parent is not None and place.parent.published.draft:
        return _wait(one, place, f"{place.base} is a draft and can still change")
    if place.parent is None and place.mine.near_landing and place.mine.tested is CheckedTree.HEAD:
        reason = "a landing touched the same directory, and the checks test this head alone"
        return Step(Action.REBASE, reason, place.base, one.number, rebase=True, ready=True)
    # Checks of the merge into the base branch include every landing. On a neighbour, they can miss one.
    near = None if place.parent is not None or place.mine.near_landing else neighbour(place)
    if near is not None:
        reason = f"land with {near.branch}, whose checks just started"
        return Step(
            Action.REBASE, reason, near.branch, one.number, rebase=True, retarget=True, ready=True
        )
    return Step(
        Action.MARK_READY, "the content is final, so start its one full run", place.base, one.number
    )


def neighbour(place: Place) -> Other | None:
    """The ready change whose checks started last, at most `hold` minutes ago, with nothing ready above it."""
    covered = {other.published.base for other in place.others if not other.published.draft}

    def joins(other: Other) -> bool:
        one = other.published
        fresh = not one.draft and one.checks is Checks.PENDING and one.state_minutes <= place.hold
        return fresh and not other.conflicts_with_mine and other.branch not in covered

    near = filter(joins, below_or_beside(place.mine.branch, place.others))
    return min(
        near,
        key=lambda other: (other.published.state_minutes, other.published.number),
        default=None,
    )


def _ready(one: Published, place: Place) -> Step:
    """The step of a change that left the draft state."""
    if place.behind or one.base != place.base:
        return _rebase(one, place)
    if one.checks is not Checks.PASSED:
        absent = f"; these never reported: {', '.join(one.missing)}" if one.missing else ""
        return _wait(one, place, f"the checks of this head are not finished{absent}")
    obstacle = blocked(place)
    if obstacle is not None:
        return _wait(one, place, obstacle)
    if place.parent is None and place.mine.near_landing:
        reason = "a landing that the checks do not include touched the same directory"
        return Step(Action.REBASE, reason, place.base, one.number, rebase=True)
    if coming(place.mine.branch, one.run_minutes, place):
        return _wait(
            one, place, "the change above is almost green; its worker lands both as one unit"
        )
    return _land(one, place)


def coming(branch: str, run_minutes: float, place: Place) -> bool:
    """A layer above this branch is green, or will be within the hold time.

    Every layer asks this question of the whole stack above it, so all workers agree on the top layer.
    """
    above = [
        other
        for other in place.others
        if other.published.base == branch and other.holds_mine and not other.published.draft
    ]

    def near(one: Published) -> bool:
        match one.checks:
            case Checks.PENDING:
                return run_minutes - one.state_minutes <= place.hold
            case Checks.PASSED:
                return one.state_minutes <= place.hold
            case Checks.FAILED | Checks.NONE:
                return False
            case _:
                assert_never(one.checks)

    rest = [other for other in place.others if other not in above]
    higher = Place(place.mine, place.parent, rest, place.trunk, place.hold)
    return any(
        near(other.published) or coming(other.branch, run_minutes, higher) for other in above
    )


def can_land(layers: Sequence[Other], trunk: str) -> bool:
    """Only a wait for its checks or its quiet period is left. A change that waits for a person holds no other."""
    found = [layer.published for layer in layers]
    return (
        found[0].base == trunk
        and all(
            not one.draft
            and one.checks in {Checks.PENDING, Checks.PASSED}
            and one.review in {Review.WAITING, Review.SETTLED}
            for one in found
        )
        and any(one.checks is Checks.PENDING or one.state_minutes <= IDLE_MINUTES for one in found)
    )


def earlier(one: Published, place: Place) -> str | None:
    """A change that can land, touches my directories, and comes first.

    The bottom layer gives a stack its place in the order, so every worker sees the same one.
    """
    mine = chain(place.parent, place.others)
    bottom = mine[0].published.number if mine else one.number
    for other in place.others:
        layers = chain(other, place.others)
        order = (layers[0].published.number, other.published.number)
        if (
            other.near_mine
            and can_land(layers, place.trunk)
            and other not in mine
            and not other.holds_mine
            and order < (bottom, one.number)
        ):
            return other.branch
    return None


def _land(one: Published, place: Place) -> Step:
    if one.review is not Review.SETTLED:
        return _wait(one, place, "the review of this head is not over")
    if place.parent is not None and place.mine.near_landing:
        reason = (
            f"a landing in the same directory is not in this stack; rebase after {place.base} lands"
        )
        return _wait(one, place, reason)
    first = earlier(one, place)
    if first is not None:
        # Both could be green alone and broken together. One of them must see the other one land.
        return _wait(one, place, f"{first} touches the same directory and comes first")
    if place.parent is not None:
        reason = "every layer down to the base branch is green"
        below = tuple(other.published.number for other in chain(place.parent, place.others))
        return Step(
            Action.LAND,
            reason,
            place.trunk,
            one.number,
            unchecked=place.mine.unchecked,
            below=below,
            head=place.mine.head,
        )
    return Step(
        Action.LAND,
        "the head is green",
        place.base,
        one.number,
        unchecked=place.mine.unchecked,
        head=place.mine.head,
    )


# --- Git and the host -------------------------------------------------------------------------


class EvidenceError(Exception):
    """One read did not give usable evidence."""


def run(
    arguments: Sequence[str], accepted: Sequence[int] = (0,)
) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            arguments,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=COMMAND_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        msg = f"{arguments[0]}: {error}"
        raise EvidenceError(msg) from None
    if result.returncode not in accepted:
        msg = f"{' '.join(arguments[:4])}: {result.stderr.strip()[-300:]}"
        raise EvidenceError(msg)
    return result


class Git:
    """The comparisons that the rule needs. They read objects and never touch the worktree."""

    def __init__(self, directory: Path) -> None:
        self._prefix: tuple[str, ...] = ("git", "-C", str(directory))

    def text(self, *arguments: str) -> str:
        return run([*self._prefix, *arguments]).stdout.strip()

    def commit(self, reference: str) -> str:
        return self.text("rev-parse", "--verify", f"{reference}^{{commit}}")

    def fetch(self, remote: str, references: Sequence[str]) -> None:
        _ = self.text("fetch", "--quiet", "--no-tags", remote, *references)

    def conflict(self, one: str, other: str) -> bool:
        found = run(
            [*self._prefix, "merge-tree", "--write-tree", "--name-only", one, other],
            (0, CONFLICT_EXIT),
        )
        return found.returncode == CONFLICT_EXIT

    def holds(self, head: str, ancestor: str) -> bool:
        return (
            run([*self._prefix, "merge-base", "--is-ancestor", ancestor, head], (0, 1)).returncode
            == 0
        )

    def known(self, head: str) -> bool:
        found = run(
            [*self._prefix, "rev-parse", "--verify", "--quiet", f"{head}^{{commit}}"], (0, 1)
        )
        return found.returncode == 0

    def committed(self, head: str) -> datetime:
        return datetime.fromisoformat(self.text("log", "-1", "--format=%cI", head)).astimezone(UTC)

    def directories(self, since: str, head: str) -> frozenset[str]:
        # A rename touches the old directory too.
        files = self.text("diff", "--name-only", "--no-renames", f"{since}...{head}").splitlines()
        return frozenset(str(PurePosixPath(name).parent) for name in files)

    def landed(self, trunk: str, since: datetime) -> tuple[str, ...]:
        """The landings after a time, or those that a head does not hold."""
        return tuple(
            self.text(
                "log", "--first-parent", "--format=%s", f"--since={since.isoformat()}", trunk
            ).splitlines()
        )

    def missing(self, trunk: str, head: str) -> tuple[str, ...]:
        return tuple(
            self.text("log", "--first-parent", "--format=%s", f"{head}..{trunk}").splitlines()
        )

    def landed_directories(self, trunk: str, since: datetime) -> frozenset[str]:
        files = self.text(
            "log",
            "--first-parent",
            "-m",
            "--name-only",
            "--no-renames",
            "--format=",
            f"--since={since.isoformat()}",
            trunk,
        ).splitlines()
        return frozenset(str(PurePosixPath(name).parent) for name in files if name)


@dataclass(frozen=True, slots=True)
class Open:
    """An open change, as the host reports it."""

    number: int
    branch: str
    base: str
    head: str
    draft: bool
    opened: datetime
    author: str


@dataclass(frozen=True, slots=True)
class CheckState:
    checks: Checks
    started: datetime | None
    finished: datetime | None
    missing: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Attempt:
    """One check run, or the statuses of one name."""

    started: datetime | None
    finished: datetime | None
    good: bool
    cancelled: bool = False


class Host(Protocol):
    """What a provider adapter supplies. Another provider needs one more class and no other change."""

    def opened(self) -> Sequence[Open]: ...
    def reference(self, one: Open) -> str: ...
    def merged(self, branch: str) -> Sequence[str]: ...
    def pushed(self, one: Open, now: datetime) -> datetime | None: ...
    def checks(self, head: str) -> CheckState: ...
    def requested(self, head: str) -> datetime | None: ...
    def review(self, one: Open, pushed: datetime) -> Review: ...


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def is_array(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def member(value: object, *path: str) -> object:
    for key in path:
        if not is_object(value) or key not in value:
            msg = f"the response has no {'.'.join(path)}"
            raise EvidenceError(msg)
        value = value[key]
    return value


def text(value: object, *path: str) -> str:
    found = member(value, *path)
    if not isinstance(found, str):
        msg = f"{'.'.join(path)} is not a text"
        raise EvidenceError(msg)
    return found


def moment(value: object, *path: str) -> datetime:
    try:
        return datetime.fromisoformat(text(value, *path)).astimezone(UTC)
    except ValueError:
        msg = f"{'.'.join(path)} is not a time"
        raise EvidenceError(msg) from None


def gh(path: str) -> object:
    try:
        found: object = json.loads(run(["gh", "api", path]).stdout)
    except ValueError:
        msg = f"no JSON from {path}"
        raise EvidenceError(msg) from None
    return found


def _replaces(newer: object, older: object, workflows: Mapping[object, object]) -> bool:
    """A provider cancels a run when a newer request needs the same check. That run says nothing about the head.

    A skipped run tested nothing, and another workflow can have a job of the same name.
    """

    def owner(one: object) -> tuple[object, object, str]:
        suite = member(one, "check_suite", "id")
        return member(one, "app", "id"), workflows.get(suite), text(one, "name")

    started, before = member(newer, "started_at"), member(older, "started_at")
    return (
        member(older, "conclusion") == "cancelled"
        and member(newer, "conclusion") not in {"cancelled", "skipped"}
        and owner(newer) == owner(older)
        and (
            started is None
            or before is None
            or moment(newer, "started_at") > moment(older, "started_at")
        )
    )


class GitHub:
    """GitHub through REST reads."""

    def __init__(
        self, repository: str, gates: Sequence[str], read: Callable[[str], object] = gh
    ) -> None:
        self._repository: str = repository
        self._at: str = f"repos/{repository}"
        self._owner: str = repository.split("/")[0]
        self._gates: frozenset[str] = frozenset(gates)
        self._read: Callable[[str], object] = read

    def _pages(self, path: str, key: str | None = None) -> list[object]:
        found: list[object] = []
        page = 1
        while True:
            answer = self._read(f"{path}{'&' if '?' in path else '?'}per_page={PAGE}&page={page}")
            items = answer if key is None else member(answer, key)
            if not is_array(items):
                msg = f"{path} gave no list"
                raise EvidenceError(msg)
            found += items
            if len(items) < PAGE:
                return found
            page += 1

    def opened(self) -> Sequence[Open]:
        found: list[Open] = []
        for item in self._pages(f"{self._at}/pulls?state=open"):
            # A fork can use the name of my branch, and no change can stand on a branch of a fork.
            source = member(item, "head", "repo")
            if source is None or text(source, "full_name") != self._repository:
                continue
            number = member(item, "number")
            if not isinstance(number, int):
                msg = "number is not a whole number"
                raise EvidenceError(msg)
            found.append(
                Open(
                    number,
                    text(item, "head", "ref"),
                    text(item, "base", "ref"),
                    text(item, "head", "sha"),
                    member(item, "draft") is True,
                    moment(item, "created_at"),
                    text(item, "user", "login"),
                )
            )
        return found

    def reference(self, one: Open) -> str:
        return f"refs/pull/{one.number}/head"

    def merged(self, branch: str) -> Sequence[str]:
        found = self._pages(f"{self._at}/pulls?state=closed&head={self._owner}:{quote(branch)}")
        return [
            text(item, "head", "sha") for item in found if member(item, "merged_at") is not None
        ]

    def pushed(self, one: Open, now: datetime) -> datetime | None:
        """When the head arrived. None means that GitHub has no record of the branch."""
        where = f"{self._at}/activity?ref=refs/heads/{quote(one.branch)}&per_page=1"
        found = self._read(where)
        if not is_array(found):
            msg = f"{where} gave no list"
            raise EvidenceError(msg)
        if not found:
            return None
        # The record can be behind the pull request. Its head then arrived just now.
        return moment(found[0], "timestamp") if text(found[0], "after") == one.head else now

    def _runs(self, head: str) -> list[object]:
        found = [
            one
            for one in self._pages(f"{self._at}/commits/{head}/check-runs", "check_runs")
            if text(one, "name") in self._gates
        ]
        if all(member(one, "conclusion") != "cancelled" for one in found):
            return found
        runs = self._pages(f"{self._at}/actions/runs?head_sha={head}", "workflow_runs")
        workflows = {member(one, "check_suite_id"): member(one, "workflow_id") for one in runs}
        return [
            one for one in found if not any(_replaces(other, one, workflows) for other in found)
        ]

    def _statuses(self, head: str) -> dict[str, Attempt]:
        """Commit statuses, which some CI providers report in place of check runs. The newest of a name counts."""
        history: dict[str, list[object]] = {}
        for item in self._pages(f"{self._at}/commits/{head}/statuses"):
            if text(item, "context") in self._gates:
                history.setdefault(text(item, "context"), []).append(item)
        return {
            name: Attempt(
                min(moment(item, "created_at") for item in found),
                None if text(found[0], "state") == "pending" else moment(found[0], "created_at"),
                good=text(found[0], "state") == "success",
            )
            for name, found in history.items()
        }

    def checks(self, head: str) -> CheckState:
        runs, statuses = self._runs(head), self._statuses(head)
        found = [
            Attempt(
                None if member(item, "started_at") is None else moment(item, "started_at"),
                moment(item, "completed_at") if member(item, "status") == "completed" else None,
                good=member(item, "conclusion") in {"success", "neutral", "skipped"},
                cancelled=member(item, "conclusion") == "cancelled",
            )
            for item in runs
        ] + list(statuses.values())
        seen = {text(item, "name") for item in runs} | statuses.keys()
        missing = tuple(sorted(self._gates - seen))
        if not found:
            return CheckState(Checks.NONE, None, None, missing)
        started = min((one.started for one in found if one.started is not None), default=None)
        ends = [one.finished for one in found if one.finished is not None]
        if len(ends) < len(found):
            return CheckState(Checks.PENDING, started, None, missing)
        # A check that never reports must not hide a failure. A cancelled run can still get its replacement.
        if any(not one.good and not (missing and one.cancelled) for one in found):
            return CheckState(Checks.FAILED, started, max(ends), missing)
        if missing:
            return CheckState(Checks.PENDING, started, None, missing)
        return CheckState(Checks.PASSED, started, max(ends), missing)

    def requested(self, head: str) -> datetime | None:
        """When GitHub made the merge that the checks test. A run that starts again tests the same merge."""
        suites = {member(item, "check_suite", "id") for item in self._runs(head)}
        created = [
            moment(item, "created_at")
            for item in self._pages(f"{self._at}/commits/{head}/check-suites", "check_suites")
            if member(item, "id") in suites
        ]
        started = [one.started for one in self._statuses(head).values() if one.started is not None]
        return min([*created, *started], default=None)

    def review(self, one: Open, pushed: datetime) -> Review:
        """REST has no thread state. A finding is open until the author of the change answers in its thread.

        A push can correct one finding and miss another one, so it answers none. A reviewer can use the account of
        the author, so the first comment of a thread is always a finding. After the answers, a change request still
        blocks, and only its reviewer can withdraw it.
        """
        reviews = self._pages(f"{self._at}/pulls/{one.number}/reviews")
        latest = {
            text(item, "user", "login"): item
            for item in reviews
            if text(item, "state") in {"APPROVED", "CHANGES_REQUESTED"}
        }
        comments = self._pages(f"{self._at}/pulls/{one.number}/comments")
        newest: dict[object, dict[str, object]] = {}
        for item in comments:
            if not is_object(item):
                msg = "a review comment is not an object"
                raise EvidenceError(msg)
            newest[item.get("in_reply_to_id") or member(item, "id")] = item
        open_threads = [
            item
            for item in newest.values()
            if text(item, "user", "login") != one.author or not item.get("in_reply_to_id")
        ]
        if open_threads:
            return Review.FINDINGS
        asked = [item for item in latest.values() if text(item, "state") == "CHANGES_REQUESTED"]
        # No thread is open here, so a request with a thread has its answer.
        threads = {member(item, "pull_request_review_id") for item in comments} if asked else set()
        if any(
            moment(item, "submitted_at") > pushed and member(item, "id") not in threads
            for item in asked
        ):
            return Review.FINDINGS
        if asked:
            return Review.RE_REVIEW
        approved = [
            item
            for item in reviews
            if text(item, "state") == "APPROVED" and member(item, "commit_id") == one.head
        ]
        return Review.SETTLED if approved else Review.WAITING


@dataclass(frozen=True, slots=True)
class Lane:
    """What the caller says about the repository and the branch."""

    branch: str
    remote: str
    trunk: str
    quiet: float
    tested: CheckedTree


def _published(one: Open, state: CheckState, review: Review, now: datetime) -> Published:
    since = state.finished or state.started
    return Published(
        number=one.number,
        base=one.base,
        draft=one.draft,
        checks=state.checks,
        state_minutes=(now - since).total_seconds() / 60 if since else 0.0,
        run_minutes=(state.finished - state.started).total_seconds() / 60
        if state.finished and state.started
        else 0.0,
        review=review,
        missing=state.missing,
    )


def finished(git: Git, host: Host, lane: Lane, trunk: str) -> bool:
    """A merged change of this name is not enough, because a branch can hold newer work."""
    merged, head = host.merged(lane.branch), f"refs/heads/{lane.branch}"
    if not merged:
        return False
    if not git.known(head):
        return True
    absent = [one for one in merged if not git.known(one)]
    if absent:
        git.fetch(lane.remote, absent)
    return any(git.holds(one, head) for one in (trunk, *merged))


def observe(
    git: Git, host: Host, lane: Lane, now: datetime
) -> tuple[Mine, tuple[Other, ...]] | None:
    """Read the host and Git once. None means that the branch already landed."""
    found = host.opened()
    trunk = "refs/lane/trunk"
    wanted = (f"+{host.reference(one)}:refs/lane/{one.number}" for one in found)
    git.fetch(lane.remote, [f"+refs/heads/{lane.trunk}:{trunk}", *wanted])
    own = next((one for one in found if one.branch == lane.branch), None)
    if own is None and finished(git, host, lane, trunk):
        return None
    head = f"refs/heads/{lane.branch}" if own is None else f"refs/lane/{own.number}"
    touched = git.directories(trunk, head)
    with ThreadPoolExecutor(REQUESTS) as pool:
        states = dict(
            zip(
                [one.number for one in found],
                pool.map(host.checks, [one.head for one in found]),
                strict=True,
            )
        )

    def review(one: Open, reference: str) -> Review:
        # A commit can be much older than its push.
        pushed = max(one.opened, host.pushed(one, now) or git.committed(reference))
        found = host.review(one, pushed)
        quiet = (now - pushed).total_seconds() / 60 >= lane.quiet
        return Review.SETTLED if found is Review.WAITING and quiet else found

    def layers(top: Open) -> tuple[Open, ...]:
        """The open changes from this one down to the base branch."""
        stack = [top]
        while under := next(
            (one for one in found if one.branch == stack[-1].base and one not in stack), None
        ):
            stack.append(under)
        return tuple(stack)

    def order(one: Open) -> tuple[int, int]:
        """The place in the order. The bottom layer gives it, as in the rule."""
        return layers(one)[-1].number, one.number

    near = {
        one.number: bool(touched & git.directories(trunk, f"refs/lane/{one.number}"))
        for one in found
    }
    # The rule reads the reviews of the layers that land with mine, and of each change that can come first.
    first: list[Open] = [
        one
        for one in found
        if own is not None and near[one.number] and not one.draft and order(one) < order(own)
    ]
    wanted_reviews = {
        one.number for top in [*([own] if own else []), *first] for one in layers(top)
    }
    read = [one for one in found if one != own and one.number in wanted_reviews]
    with ThreadPoolExecutor(REQUESTS) as pool:
        reviews = dict(
            zip(
                [one.number for one in read],
                pool.map(review, read, [f"refs/lane/{one.number}" for one in read]),
                strict=True,
            )
        )

    def compare(one: Open) -> Other:
        reference = f"refs/lane/{one.number}"
        in_mine, holds_mine = git.holds(head, reference), git.holds(reference, head)
        return Other(
            branch=one.branch,
            published=_published(
                one,
                states[one.number],
                reviews.get(one.number, Review.WAITING),
                now,
            ),
            conflicts_with_mine=not in_mine and not holds_mine and git.conflict(reference, head),
            in_mine=in_mine,
            holds_mine=holds_mine,
            near_mine=near[one.number],
        )

    others = tuple(compare(one) for one in found if one.branch != lane.branch)
    conflict = git.conflict(trunk, head)
    if own is None:
        unpublished = Mine(
            lane.branch,
            None,
            conflict,
            (),
            near_landing=False,
            tested=lane.tested,
            head=git.commit(head),
        )
        return unpublished, others
    mine = _published(own, states[own.number], review(own, head), now)
    requested = (
        host.requested(own.head)
        if lane.tested is CheckedTree.MERGE and own.base == lane.trunk
        else None
    )
    if requested is None:
        unchecked, landed = git.missing(trunk, head), git.directories(head, trunk)
    else:
        unchecked, landed = git.landed(trunk, requested), git.landed_directories(trunk, requested)
    near_landing = bool(landed & touched)
    return Mine(lane.branch, mine, conflict, unchecked, near_landing, lane.tested, own.head), others


def landing(step: Step) -> list[str]:
    if not step.below:
        return [f"gh pr merge {step.number} --squash --match-head-commit {step.head}"]
    # `gh pr merge` on an upper layer merges into the branch below it, and lands nothing.
    layers = " ".join(str(number) for number in (*step.below, step.number))
    return [f"gh stack link --base {step.base} {layers}", f"gh stack merge {step.number}"]


def commands(step: Step, remote: str) -> list[str]:
    """The step as Git and GitHub commands.

    With `--force-if-includes`, the push stops when the remote branch has a commit that this checkout never held.
    A plain rebase can bring back a commit that the change below removed. `--fork-point` would instead drop a commit
    that moved from there to this change, and nobody would see it.
    """
    rebase = [f"git fetch {remote}", f"git rebase {remote}/{step.base}"]
    lines = [f"gh pr ready {step.number} --undo"] if step.undo_ready else []
    match step.action:
        case Action.OPEN_DRAFT:
            return [
                *(rebase if step.rebase else []),
                f"git push -u {remote} HEAD",
                f"gh pr create --draft --base {step.base}",
            ]
        case Action.FIX:
            return [*lines, "make the fix and commit it", "git push"]
        case Action.REBASE:
            return [
                *rebase,
                "git push --force-with-lease --force-if-includes",
                *([f"gh pr edit {step.number} --base {step.base}"] if step.retarget else []),
                *([f"gh pr ready {step.number}"] if step.ready else []),
            ]
        case Action.MARK_READY:
            return [f"gh pr ready {step.number}"]
        case Action.LAND:
            return landing(step)
        case Action.WAIT | Action.DONE:
            return []
        case _:
            assert_never(step.action)


def report(step: Step, remote: str) -> dict[str, object]:
    return {
        "type": step.action.value,
        "reason": step.reason,
        "number": step.number,
        "base": step.base,
        "commands": commands(step, remote),
        **({"unchecked": list(step.unchecked), "before": UNCHECKED} if step.unchecked else {}),
        **({"before": REBASED.format(base=f"{remote}/{step.base}")} if step.rebase else {}),
    }


PROVIDERS: dict[str, Callable[[str, Sequence[str]], Host]] = {"github": GitHub}


class Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> Never:
        raise EvidenceError(message)


def main(arguments: Sequence[str] | None = None) -> int:
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    _ = parser.add_argument("--provider", choices=sorted(PROVIDERS), default="github")
    _ = parser.add_argument("--repo", required=True, metavar="OWNER/NAME")
    _ = parser.add_argument("--branch", required=True)
    _ = parser.add_argument("--base", required=True, help="the branch on which changes land")
    _ = parser.add_argument("--remote", default="origin")
    _ = parser.add_argument("--directory", type=Path, default=Path())
    _ = parser.add_argument(
        "--check",
        action="append",
        required=True,
        metavar="NAME",
        help="a check that must pass; repeat the option for each one",
    )
    _ = parser.add_argument(
        "--tested",
        choices=[one.value for one in CheckedTree],
        default=CheckedTree.HEAD.value,
        help="what the checks test: the head of the change alone, or its merge into the base",
    )
    _ = parser.add_argument(
        "--quiet", type=float, default=20.0, help="minutes without a push that end a review round"
    )
    _ = parser.add_argument(
        "--hold",
        type=float,
        default=15.0,
        help="minutes that a green change waits for the green change above it",
    )
    _ = parser.add_argument(
        "--wait",
        type=float,
        default=0.0,
        metavar="MINUTES",
        help="read again each minute while the step is WAIT",
    )
    try:
        options = parser.parse_args(arguments)
        host, git = PROVIDERS[options.provider](options.repo, options.check), Git(options.directory)
        lane = Lane(
            options.branch, options.remote, options.base, options.quiet, CheckedTree(options.tested)
        )
        limit = time.monotonic() + 60 * float(options.wait)
        while True:
            seen = observe(git, host, lane, datetime.now(UTC))
            step = (
                Step(Action.DONE, "the change landed", options.base)
                if seen is None
                else decide(*seen, options.base, options.hold)
            )
            if step.action is not Action.WAIT or time.monotonic() + POLL_SECONDS > limit:
                break
            time.sleep(POLL_SECONDS)
    except EvidenceError as error:
        print(json.dumps({"type": "NO_EVIDENCE", "detail": str(error)}))
        return 2
    print(json.dumps(report(step, options.remote), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
