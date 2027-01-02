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
- A green head stays as it is when the base branch moves, unless a landing since its checks started
  touched a directory that the change touches.
- A change that becomes ready soon after another one stands on it, although they do not conflict. Its
  run has not started, so this costs nothing, and both land with one run on the base branch.
- A stack whose layers are green lands from its top layer, as one unit. No layer waits long for the
  next one: the wait ends when the lowest layer has been green for the hold time.

Exit codes: 0 = a step; 2 = the evidence is missing or the arguments are wrong.

It does NOT establish that the merge is authorized, that a landing in another directory cannot break
the change, or that every required check passed. Use merge_verdict.py directly before a merge.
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

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

PAGE = 100
REQUESTS = 8
COMMAND_SECONDS = 120
POLL_SECONDS = 60
CONFLICT_EXIT = 1


class Checks(StrEnum):
    NONE = "NONE"
    PENDING = "PENDING"
    PASSED = "PASSED"
    FAILED = "FAILED"


class Review(StrEnum):
    """`SETTLED` means approved, or no push and no open finding for the quiet period."""

    WAITING = "WAITING"
    FINDINGS = "FINDINGS"
    SETTLED = "SETTLED"


class Action(StrEnum):
    OPEN_DRAFT = "OPEN_DRAFT"
    FIX = "FIX"
    REBASE = "REBASE"
    MARK_READY = "MARK_READY"
    WAIT = "WAIT"
    LAND = "LAND"
    DONE = "DONE"


@dataclass(frozen=True, slots=True)
class Published:
    """What the host knows about an open change. A lower number opened earlier."""

    number: int
    base: str
    draft: bool
    checks: Checks
    # Minutes since the checks started while they run, and since they finished after that.
    state_minutes: float
    review: Review


@dataclass(frozen=True, slots=True)
class Other:
    """An open change of another worker, compared with mine in Git."""

    branch: str
    published: Published
    conflicts_with_mine: bool
    in_mine: bool
    holds_mine: bool


@dataclass(frozen=True, slots=True)
class Mine:
    branch: str
    published: Published | None
    conflicts_with_trunk: bool
    # A landing since my checks started touched a directory that I touch.
    near_landing: bool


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


def decide(mine: Mine, others: Sequence[Other], trunk: str, hold: float) -> Step:
    """The next step for my branch. A pure function of what every worker can read."""
    parent = parent_of(mine, others)
    base = trunk if parent is None else parent.branch
    behind = mine.conflicts_with_trunk if parent is None else not parent.in_mine
    one = mine.published
    if one is None:
        why = "it conflicts with that open change" if parent else "it conflicts with no open change"
        # A rebase onto a draft would repeat when the draft changes, so it waits.
        return Step(Action.OPEN_DRAFT, f"stand on {base}: {why}", base, rebase=parent is None and behind)
    number, retarget = one.number, one.base != base

    def wait(reason: str) -> Step:
        return Step(Action.WAIT, reason, base, number)

    if one.review is Review.FINDINGS:
        return Step(Action.FIX, "answer every review finding in one push", base, number, undo_ready=not one.draft)
    if one.checks is Checks.FAILED:
        return Step(Action.FIX, "the checks failed; fix the cause in one push", base, number, undo_ready=not one.draft)
    if one.draft and one.review is Review.WAITING:
        return wait("the review round is not over")
    if behind or retarget:
        if parent is not None and parent.published.draft:
            return wait(f"{base} is a draft and can still change; rebase once, after it is ready")
        return Step(Action.REBASE, f"stand on the current {base}", base, number, rebase=True, retarget=retarget)
    if one.draft:
        if parent is not None and parent.published.draft:
            return wait(f"{base} is a draft and can still change")
        near = neighbour(mine.branch, others, hold) if parent is None else None
        if near is not None:
            return Step(Action.REBASE, f"land with {near.branch}, whose checks just started", near.branch, number, rebase=True, retarget=True, ready=True)
        return Step(Action.MARK_READY, "the content is final, so start its one full run", base, number)
    return _ready(mine, one, parent, others, base, hold)


def neighbour(branch: str, others: Sequence[Other], hold: float) -> Other | None:
    """The ready change whose checks started last, at most `hold` minutes ago, with nothing ready above it."""
    covered = {other.published.base for other in others if not other.published.draft}
    near = [
        other for other in below_or_beside(branch, others)
        if not other.published.draft and other.published.checks is Checks.PENDING and other.published.state_minutes <= hold
        and not other.conflicts_with_mine and other.branch not in covered
    ]  # fmt: skip
    return min(near, key=lambda other: (other.published.state_minutes, other.published.number), default=None)


def lowest(one: Published, others: Sequence[Other]) -> Published:
    """The bottom layer of the stack that holds this change."""
    by_branch = {other.branch: other.published for other in others}
    while one.base in by_branch:
        one = by_branch.pop(one.base)
    return one


def _ready(mine: Mine, one: Published, parent: Other | None, others: Sequence[Other], base: str, hold: float) -> Step:
    """The step of a change that left the draft state and stands on its current base."""

    def wait(reason: str) -> Step:
        return Step(Action.WAIT, reason, base, one.number)

    match one.checks:
        case Checks.PENDING | Checks.NONE:
            return wait("the checks of this head are not finished")
        case Checks.FAILED:
            return Step(Action.FIX, "the checks failed; fix the cause in one push", base, one.number, undo_ready=True)
        case Checks.PASSED:
            pass
        case _:
            assert_never(one.checks)
    if parent is not None and parent.published.checks is not Checks.PASSED:
        return wait(f"{base} is below this change and is not green")
    above = [
        other.published for other in others
        if other.published.base == mine.branch and other.holds_mine and not other.published.draft
    ]  # fmt: skip
    # The bottom layer waits for one run above it. A higher layer adds another run only while the bottom is fresh.
    patient = parent is None or lowest(one, others).state_minutes <= hold
    if any((other.checks is Checks.PENDING and patient) or (other.checks is Checks.PASSED and other.state_minutes <= hold) for other in above):
        return wait("the change above is almost green; its worker lands both as one unit")
    if parent is None and mine.near_landing:
        return Step(Action.REBASE, "a landing since the checks started touched the same directory", base, one.number, rebase=True)
    return Step(Action.LAND, "every layer down to the base branch is green" if parent else "the head is green", base, one.number)


# --- Git and the host -------------------------------------------------------------------------


class EvidenceError(Exception):
    """One read did not give usable evidence."""


def run(arguments: Sequence[str], accepted: Sequence[int] = (0,)) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(arguments, capture_output=True, encoding="utf-8", errors="replace", timeout=COMMAND_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise EvidenceError(f"{arguments[0]}: {error}") from None
    if result.returncode not in accepted:
        raise EvidenceError(f"{' '.join(arguments[:4])}: {result.stderr.strip()[-300:]}")
    return result


class Git:
    """The comparisons that the rule needs. They read objects and never touch the worktree."""

    def __init__(self, directory: Path) -> None:
        self._prefix: tuple[str, ...] = ("git", "-C", str(directory))

    def text(self, *arguments: str) -> str:
        return run([*self._prefix, *arguments]).stdout.strip()

    def fetch(self, remote: str, references: Sequence[str]) -> None:
        _ = self.text("fetch", "--quiet", "--no-tags", remote, *references)

    def conflict(self, one: str, other: str) -> bool:
        found = run([*self._prefix, "merge-tree", "--write-tree", "--name-only", one, other], (0, CONFLICT_EXIT))
        return found.returncode == CONFLICT_EXIT

    def holds(self, head: str, ancestor: str) -> bool:
        return run([*self._prefix, "merge-base", "--is-ancestor", ancestor, head], (0, 1)).returncode == 0

    def directories(self, since: str, head: str) -> frozenset[str]:
        files = self.text("diff", "--name-only", f"{since}...{head}").splitlines()
        return frozenset(str(PurePosixPath(name).parent) for name in files)

    def landed_directories(self, trunk: str, since: datetime) -> frozenset[str]:
        files = self.text("log", "--first-parent", "-m", "--name-only", "--format=", f"--since={since.isoformat()}", trunk).splitlines()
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


class Host(Protocol):
    """What a provider adapter supplies. Another provider needs one more class and no other change."""

    def opened(self) -> Sequence[Open]: ...
    def reference(self, one: Open) -> str: ...
    def merged(self, branch: str) -> bool: ...
    def checks(self, head: str) -> CheckState: ...
    def review(self, one: Open, pushed: datetime) -> Review: ...


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def is_array(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def member(value: object, *path: str) -> object:
    for key in path:
        if not is_object(value) or key not in value:
            raise EvidenceError(f"the response has no {'.'.join(path)}")
        value = value[key]
    return value


def text(value: object, *path: str) -> str:
    found = member(value, *path)
    if not isinstance(found, str):
        raise EvidenceError(f"{'.'.join(path)} is not a text")
    return found


def moment(value: object, *path: str) -> datetime:
    try:
        return datetime.fromisoformat(text(value, *path)).astimezone(UTC)
    except ValueError:
        raise EvidenceError(f"{'.'.join(path)} is not a time") from None


def gh(path: str) -> object:
    try:
        found: object = json.loads(run(["gh", "api", path]).stdout)
    except ValueError:
        raise EvidenceError(f"no JSON from {path}") from None
    return found


class GitHub:
    """GitHub through REST reads."""

    def __init__(self, repository: str, gate: str | None, read: Callable[[str], object] = gh) -> None:
        self._at: str = f"repos/{repository}"
        self._owner: str = repository.split("/")[0]
        self._gate: str | None = gate
        self._read: Callable[[str], object] = read

    def _pages(self, path: str, key: str | None = None) -> list[object]:
        found: list[object] = []
        page = 1
        while True:
            answer = self._read(f"{path}{'&' if '?' in path else '?'}per_page={PAGE}&page={page}")
            items = answer if key is None else member(answer, key)
            if not is_array(items):
                raise EvidenceError(f"{path} gave no list")
            found += items
            if len(items) < PAGE:
                return found
            page += 1

    def opened(self) -> Sequence[Open]:
        found: list[Open] = []
        for item in self._pages(f"{self._at}/pulls?state=open"):
            number = member(item, "number")
            if not isinstance(number, int):
                raise EvidenceError("number is not a whole number")
            found.append(
                Open(number, text(item, "head", "ref"), text(item, "base", "ref"), text(item, "head", "sha"), member(item, "draft") is True, moment(item, "created_at"), text(item, "user", "login"))
            )
        return found

    def reference(self, one: Open) -> str:
        return f"refs/pull/{one.number}/head"

    def merged(self, branch: str) -> bool:
        found = self._pages(f"{self._at}/pulls?state=closed&head={self._owner}:{branch}")
        return any(member(item, "merged_at") is not None for item in found)

    def checks(self, head: str) -> CheckState:
        named = f"?check_name={self._gate}" if self._gate else ""
        found = self._pages(f"{self._at}/commits/{head}/check-runs{named}", "check_runs")
        if not found:
            return CheckState(Checks.NONE, None, None)
        started = min((moment(item, "started_at") for item in found if member(item, "started_at") is not None), default=None)
        if any(member(item, "status") != "completed" for item in found):
            return CheckState(Checks.PENDING, started, None)
        finished = max(moment(item, "completed_at") for item in found)
        good = all(member(item, "conclusion") in {"success", "neutral", "skipped"} for item in found)
        return CheckState(Checks.PASSED if good else Checks.FAILED, started, finished)

    def review(self, one: Open, pushed: datetime) -> Review:
        """REST has no thread state. A finding is open until its author pushes or answers."""
        reviews = self._pages(f"{self._at}/pulls/{one.number}/reviews")
        latest = {text(item, "user", "login"): text(item, "state") for item in reviews if text(item, "state") in {"APPROVED", "CHANGES_REQUESTED"}}
        comments = self._pages(f"{self._at}/pulls/{one.number}/comments")
        newest: dict[object, object] = {}
        for item in comments:
            first = item.get("in_reply_to_id") if is_object(item) else None
            newest[first or member(item, "id")] = item
        open_threads = [item for item in newest.values() if text(item, "user", "login") != one.author and moment(item, "created_at") > pushed]
        if open_threads or "CHANGES_REQUESTED" in latest.values():
            return Review.FINDINGS
        approved = [item for item in reviews if text(item, "state") == "APPROVED" and member(item, "commit_id") == one.head]
        return Review.SETTLED if approved else Review.WAITING


def observe(git: Git, host: Host, branch: str, remote: str, trunk: str, quiet: float, now: datetime) -> tuple[Mine, tuple[Other, ...]] | None:
    """Read the host and Git once. None means that the branch already landed."""
    found = host.opened()
    git.fetch(remote, [f"+refs/heads/{trunk}:refs/lane/trunk", *(f"+{host.reference(one)}:refs/lane/{one.number}" for one in found)])
    own = next((one for one in found if one.branch == branch), None)
    if own is None and host.merged(branch):
        return None
    head = f"refs/heads/{branch}" if own is None else f"refs/lane/{own.number}"
    with ThreadPoolExecutor(REQUESTS) as pool:
        states = dict(zip([one.number for one in found], pool.map(lambda one: host.checks(one.head), found), strict=True))

    def published(one: Open, review: Review) -> Published:
        state = states[one.number]
        since = state.finished or state.started
        return Published(one.number, one.base, one.draft, state.checks, (now - since).total_seconds() / 60 if since else 0.0, review)

    def compare(one: Open) -> Other:
        reference = f"refs/lane/{one.number}"
        in_mine, holds_mine = git.holds(head, reference), git.holds(reference, head)
        conflict = not in_mine and not holds_mine and git.conflict(reference, head)
        # The rule reads the review of my change only.
        return Other(one.branch, published(one, Review.WAITING), conflict, in_mine, holds_mine)

    others = tuple(compare(one) for one in found if one.branch != branch)
    mine: Published | None = None
    near = False
    if own is not None:
        pushed = max(own.opened, datetime.fromisoformat(git.text("log", "-1", "--format=%cI", head)).astimezone(UTC))
        review = host.review(own, pushed)
        if review is Review.WAITING and (now - pushed).total_seconds() / 60 >= quiet:
            review = Review.SETTLED
        mine = published(own, review)
        started = states[own.number].started
        near = started is not None and bool(git.landed_directories("refs/lane/trunk", started) & git.directories("refs/lane/trunk", head))
    return Mine(branch, mine, git.conflict("refs/lane/trunk", head), near), others


def commands(step: Step, remote: str) -> list[str]:
    """The step as Git and GitHub commands."""
    rebase = [f"git fetch {remote}", f"git rebase {remote}/{step.base}"]
    lines = [f"gh pr ready {step.number} --undo"] if step.undo_ready else []
    match step.action:
        case Action.OPEN_DRAFT:
            return [*(rebase if step.rebase else []), f"git push -u {remote} HEAD", f"gh pr create --draft --base {step.base}"]
        case Action.FIX:
            return [*lines, "make the fix and commit it", "git push"]
        case Action.REBASE:
            return [*rebase, "git push --force-with-lease", *([f"gh pr edit {step.number} --base {step.base}"] if step.retarget else []), *([f"gh pr ready {step.number}"] if step.ready else [])]
        case Action.MARK_READY:
            return [f"gh pr ready {step.number}"]
        case Action.LAND:
            return [f"gh pr merge {step.number} --squash"]
        case Action.WAIT | Action.DONE:
            return []
        case _:
            assert_never(step.action)


def report(step: Step, remote: str) -> dict[str, object]:
    return {"type": step.action.value, "reason": step.reason, "number": step.number, "base": step.base, "commands": commands(step, remote)}


PROVIDERS: dict[str, Callable[[str, str | None], Host]] = {"github": GitHub}


class Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> Never:
        raise EvidenceError(message)


def main(arguments: Sequence[str] | None = None) -> int:
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--provider", choices=sorted(PROVIDERS), default="github")
    parser.add_argument("--repo", required=True, metavar="OWNER/NAME")
    parser.add_argument("--branch", required=True)
    parser.add_argument("--base", required=True, help="the branch on which changes land")
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--directory", type=Path, default=Path())
    parser.add_argument("--check", help="the one check that must pass; without it, every check must pass")
    parser.add_argument("--quiet", type=float, default=20.0, help="minutes without a push that end a review round")
    parser.add_argument("--hold", type=float, default=15.0, help="minutes that a green change waits for the green change above it")
    parser.add_argument("--wait", type=float, default=0.0, metavar="MINUTES", help="read again each minute while the step is WAIT")
    try:
        options = parser.parse_args(arguments)
        host, git = PROVIDERS[options.provider](options.repo, options.check), Git(options.directory)
        limit = time.monotonic() + 60 * float(options.wait)
        while True:
            seen = observe(git, host, options.branch, options.remote, options.base, options.quiet, datetime.now(UTC))
            step = Step(Action.DONE, "the change landed", options.base) if seen is None else decide(*seen, options.base, options.hold)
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
