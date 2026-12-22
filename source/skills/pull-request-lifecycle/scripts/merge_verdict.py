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
"""Say from GitHub's own records whether one exact pull request head may merge now.

This is one snapshot through `gh api` REST GET calls. It does not wait, merge, approve, or write.
Exit codes: 0 = READY; 1 = the evidence was read and the head may not merge;
2 = evidence is missing or unusable, or the arguments are wrong.

It does NOT establish:
- that the user authorized the merge. READY is not an authorization;
- that the head is still current when the merge runs. Pass the printed `head` to the merge
  (`gh pr merge --match-head-commit`, or `sha` in the REST merge call);
- that a check tested the right thing, or that checks outside `required_checks` passed;
- that a later run really is a re-run. Two jobs with one name in one workflow run that run in
  sequence (through `needs`) look like a re-run, so the later result replaces the earlier one;
- which rule blocks the merge when the outcome is BLOCKED_BY_RULES.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from enum import StrEnum
from http import HTTPStatus
from typing import Literal, NewType, NoReturn, TypeGuard, assert_never, override
from urllib.parse import quote

PAGE_SIZE = 100
REQUEST_SECONDS = 60

Sha = NewType("Sha", str)
CheckName = NewType("CheckName", str)
AppId = NewType("AppId", int)


class Outcome(StrEnum):
    """Every result. The declaration order is the precedence when several problems hold.

    An evidence gap always wins, because the other facts are then partial. Next come the facts
    that make this head the wrong question, the problems that need an edit, the problems that
    need a person or a trigger, and last the problems that time can clear.
    """

    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"
    GH_MISSING = "GH_MISSING"
    GH_UNAUTHENTICATED = "GH_UNAUTHENTICATED"
    RATE_LIMITED = "RATE_LIMITED"
    ACCESS_DENIED = "ACCESS_DENIED"
    NOT_FOUND = "NOT_FOUND"
    GITHUB_UNAVAILABLE = "GITHUB_UNAVAILABLE"
    INCOMPLETE_PAGES = "INCOMPLETE_PAGES"
    MALFORMED_RESPONSE = "MALFORMED_RESPONSE"
    SNAPSHOT_CHANGED = "SNAPSHOT_CHANGED"
    HEAD_MOVED = "HEAD_MOVED"
    ALREADY_MERGED = "ALREADY_MERGED"
    CLOSED = "CLOSED"
    DRAFT = "DRAFT"
    CONFLICTED = "CONFLICTED"
    CHECKS_FAILED = "CHECKS_FAILED"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    BEHIND_BASE = "BEHIND_BASE"
    NO_CHECKS = "NO_CHECKS"
    CHECKS_MISSING = "CHECKS_MISSING"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    CHECKS_PENDING = "CHECKS_PENDING"
    MERGEABILITY_UNKNOWN = "MERGEABILITY_UNKNOWN"
    BLOCKED_BY_RULES = "BLOCKED_BY_RULES"
    READY = "READY"


type Gap = Literal[
    Outcome.INVALID_ARGUMENTS,
    Outcome.GH_MISSING,
    Outcome.GH_UNAUTHENTICATED,
    Outcome.RATE_LIMITED,
    Outcome.ACCESS_DENIED,
    Outcome.NOT_FOUND,
    Outcome.GITHUB_UNAVAILABLE,
    Outcome.INCOMPLETE_PAGES,
    Outcome.MALFORMED_RESPONSE,
    Outcome.SNAPSHOT_CHANGED,
]
type Problem = Literal[
    Outcome.HEAD_MOVED,
    Outcome.ALREADY_MERGED,
    Outcome.CLOSED,
    Outcome.DRAFT,
    Outcome.CONFLICTED,
    Outcome.CHECKS_FAILED,
    Outcome.CHANGES_REQUESTED,
    Outcome.BEHIND_BASE,
    Outcome.NO_CHECKS,
    Outcome.CHECKS_MISSING,
    Outcome.REVIEW_REQUIRED,
    Outcome.CHECKS_PENDING,
    Outcome.MERGEABILITY_UNKNOWN,
    Outcome.BLOCKED_BY_RULES,
]


def exit_code(outcome: Outcome) -> int:
    match outcome:
        case Outcome.READY:
            return 0
        case (
            Outcome.HEAD_MOVED
            | Outcome.ALREADY_MERGED
            | Outcome.CLOSED
            | Outcome.DRAFT
            | Outcome.CONFLICTED
            | Outcome.CHECKS_FAILED
            | Outcome.CHANGES_REQUESTED
            | Outcome.BEHIND_BASE
            | Outcome.NO_CHECKS
            | Outcome.CHECKS_MISSING
            | Outcome.REVIEW_REQUIRED
            | Outcome.CHECKS_PENDING
            | Outcome.BLOCKED_BY_RULES
        ):
            return 1
        case (
            Outcome.INVALID_ARGUMENTS
            | Outcome.GH_MISSING
            | Outcome.GH_UNAUTHENTICATED
            | Outcome.RATE_LIMITED
            | Outcome.ACCESS_DENIED
            | Outcome.NOT_FOUND
            | Outcome.GITHUB_UNAVAILABLE
            | Outcome.INCOMPLETE_PAGES
            | Outcome.MALFORMED_RESPONSE
            | Outcome.SNAPSHOT_CHANGED
            | Outcome.MERGEABILITY_UNKNOWN
        ):
            return 2
        case _:
            assert_never(outcome)


class EvidenceError(Exception):
    """One read did not give usable evidence. `main` turns it into the named outcome."""

    def __init__(self, gap: Gap, detail: str) -> None:
        super().__init__(detail)
        self.gap: Gap = gap
        self.detail: str = detail


# --- GitHub responses -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Response:
    status: int
    headers: Mapping[str, str]
    body: str


type Reader = Callable[[str], Response]


def gh_read(path: str) -> Response:
    """Send one GET through `gh api`. `-i` keeps the status and body of an error response."""
    # A forced terminal makes gh color the JSON.
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in {"GH_FORCE_TTY", "CLICOLOR_FORCE"}
    }
    accept, version = "Accept: application/vnd.github+json", "X-GitHub-Api-Version: 2022-11-28"
    try:
        result = subprocess.run(
            ["gh", "api", "--method", "GET", "-i", "-H", accept, "-H", version, path],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=REQUEST_SECONDS,
            check=False,
            env=environment,
        )
    except subprocess.TimeoutExpired as error:
        detail = f"no answer in {REQUEST_SECONDS} seconds: {path}"
        raise EvidenceError(Outcome.GITHUB_UNAVAILABLE, detail) from error
    except OSError as error:
        raise EvidenceError(Outcome.GH_MISSING, f"cannot start gh: {error.strerror}") from error
    return gh_response(path, result.returncode, result.stdout, result.stderr)


def gh_response(path: str, returncode: int, stdout: str, stderr: str) -> Response:
    head, _, body = stdout.partition("\n\n")
    lines = head.splitlines()
    status = re.match(r"HTTP/\S+ (\d{3})\b", head)
    if status is None:
        reason = stderr.strip() or f"gh exited with {returncode} and no HTTP response"
        # `gh help exit-codes`: 4 means that the command requires authentication.
        gap = Outcome.GH_UNAUTHENTICATED if returncode == 4 else Outcome.GITHUB_UNAVAILABLE  # noqa: PLR2004 - gh owns this number; the comment above names its meaning.
        raise EvidenceError(gap, f"{path}: {reason}")
    pairs = (line.partition(":") for line in lines[1:])
    headers = {name.strip().lower(): value.strip() for name, _, value in pairs}
    return Response(int(status[1]), headers, body)


def decode(path: str, body: str) -> object:
    try:
        document: object = json.loads(body)
    except ValueError as error:
        raise EvidenceError(Outcome.MALFORMED_RESPONSE, f"{path}: not JSON") from error
    return document


def is_mapping(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def is_sequence(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def error_message(body: str) -> str:
    try:
        document: object = json.loads(body)
    except ValueError:
        return body.strip()[:200]
    return str(document.get("message", "")) if is_mapping(document) else ""


def accepted(path: str, response: Response) -> object:
    """Return the document of a 200 response, or raise the gap that the status names."""
    if response.status == HTTPStatus.OK:
        return decode(path, response.body)
    message = error_message(response.body)
    detail = f"{path}: HTTP {response.status} {message}".rstrip()
    limited = (
        response.headers.get("x-ratelimit-remaining") == "0"
        or "retry-after" in response.headers
        or "rate limit" in message.lower()
    )
    match response.status:
        case HTTPStatus.TOO_MANY_REQUESTS:
            raise EvidenceError(Outcome.RATE_LIMITED, detail)
        case HTTPStatus.FORBIDDEN if limited:
            raise EvidenceError(Outcome.RATE_LIMITED, detail)
        case HTTPStatus.FORBIDDEN:
            raise EvidenceError(Outcome.ACCESS_DENIED, detail)
        case HTTPStatus.UNAUTHORIZED:
            raise EvidenceError(Outcome.GH_UNAUTHENTICATED, detail)
        case HTTPStatus.NOT_FOUND:
            raise EvidenceError(Outcome.NOT_FOUND, detail)
        case _:
            raise EvidenceError(Outcome.GITHUB_UNAVAILABLE, detail)


@dataclass(frozen=True, slots=True)
class Node:
    """A JSON object and the request that returned it, so that each parse failure names both."""

    source: str
    value: dict[str, object]

    @staticmethod
    def of(source: str, value: object) -> "Node":
        if not is_mapping(value):
            raise EvidenceError(Outcome.MALFORMED_RESPONSE, f"{source}: expected an object")
        return Node(source, value)

    def fail(self, key: str) -> NoReturn:
        raise EvidenceError(Outcome.MALFORMED_RESPONSE, f"{self.source}: unusable field {key!r}")

    def node(self, key: str) -> "Node":
        return Node.of(f"{self.source} {key}", self.value.get(key))

    def optional_node(self, key: str) -> "Node | None":
        return None if self.value.get(key) is None else self.node(key)

    def nodes(self, key: str) -> "list[Node]":
        value = self.value.get(key)
        if not is_sequence(value):
            self.fail(key)
        return [Node.of(f"{self.source} {key}", item) for item in value]

    def text(self, key: str) -> str:
        value = self.value.get(key)
        if not isinstance(value, str) or not value:
            self.fail(key)
        return value

    def optional_text(self, key: str) -> str | None:
        return None if self.value.get(key) is None else self.text(key)

    def optional_time(self, key: str) -> datetime | None:
        """Return a time with an offset. A missing or unreadable time is None: it proves nothing."""
        value = self.value.get(key)
        if not isinstance(value, str):
            return None
        try:
            moment = datetime.fromisoformat(value)
        except ValueError:
            return None
        return None if moment.tzinfo is None else moment

    def integer(self, key: str) -> int:
        value = self.value.get(key)
        if not isinstance(value, int) or isinstance(value, bool):
            self.fail(key)
        return value

    def boolean(self, key: str) -> bool:
        value = self.value.get(key)
        if not isinstance(value, bool):
            self.fail(key)
        return value

    def member[E: StrEnum](self, key: str, kind: type[E]) -> E:
        value = self.text(key)
        found = next((item for item in kind if item.value == value), None)
        if found is None:
            self.fail(key)
        return found


def one(read: Reader, path: str) -> Node:
    return Node.of(path, accepted(path, read(path)))


def listed(read: Reader, path: str) -> list[Node]:
    """Read every page of an endpoint that returns a bare array.

    Only a short page without a link to a next page ends it.
    """
    items: list[Node] = []
    page = 0
    linked = False
    while linked or len(items) == page * PAGE_SIZE:
        page += 1
        url = f"{path}?per_page={PAGE_SIZE}&page={page}"
        response = read(url)
        document = accepted(url, response)
        linked = 'rel="next"' in response.headers.get("link", "")
        if not is_sequence(document):
            raise EvidenceError(Outcome.MALFORMED_RESPONSE, f"{url}: expected an array")
        items.extend(Node.of(url, item) for item in document)
    return items


def counted(read: Reader, path: str, key: str) -> list[Node]:
    """Read every page of an endpoint that returns `total_count`, and require exactly that many."""
    items: dict[int, Node] = {}
    page = 0
    while True:
        page += 1
        separator = "&" if "?" in path else "?"
        url = f"{path}{separator}per_page={PAGE_SIZE}&page={page}"
        document = one(read, url)
        total, fresh = document.integer("total_count"), document.nodes(key)
        items.update((item.integer("id"), item) for item in fresh)
        if len(items) == total:
            return list(items.values())
        if len(items) > total or len(fresh) < PAGE_SIZE:
            detail = f"{url}: read {len(items)} entries, but total_count is {total}"
            raise EvidenceError(Outcome.INCOMPLETE_PAGES, detail)


# --- Facts ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Target:
    repository: str
    pull_request: int
    head: Sha
    named_checks: tuple[CheckName, ...]


class PullState(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class MergeState(StrEnum):
    """`mergeable_state`: GitHub's own summary of conflicts, rules, and required checks."""

    CLEAN = "clean"
    UNSTABLE = "unstable"
    HAS_HOOKS = "has_hooks"
    BLOCKED = "blocked"
    BEHIND = "behind"
    DIRTY = "dirty"
    DRAFT = "draft"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class PullRequest:
    head: Sha
    base: str
    state: PullState
    merged: bool
    draft: bool
    mergeable: bool | None
    mergeable_state: MergeState


def read_pull(read: Reader, target: Target) -> PullRequest:
    node = one(read, f"repos/{target.repository}/pulls/{target.pull_request}")
    if "mergeable" not in node.value:
        node.fail("mergeable")
    return PullRequest(
        head=Sha(node.node("head").text("sha")),
        base=node.node("base").text("ref"),
        state=node.member("state", PullState),
        merged=node.boolean("merged"),
        draft=node.boolean("draft"),
        mergeable=None if node.value["mergeable"] is None else node.boolean("mergeable"),
        mergeable_state=node.member("mergeable_state", MergeState),
    )


@dataclass(frozen=True, slots=True)
class Requirement:
    """A required check. `app` is None when any app or commit status may report it."""

    name: CheckName
    app: AppId | None


@dataclass(frozen=True, slots=True)
class BaseRules:
    requirements: frozenset[Requirement]
    approvals: int
    kinds: tuple[str, ...]


def requirement(node: Node, app_key: str) -> Requirement:
    # Classic protection writes -1, and both sources write null, when any app may report the check.
    app = None if node.value.get(app_key) is None else node.integer(app_key)
    return Requirement(CheckName(node.text("context")), None if app in {None, -1} else AppId(app))


def read_protection(read: Reader, repository: str, base: str) -> frozenset[Requirement]:
    path = f"repos/{repository}/branches/{base}/protection/required_status_checks"
    response = read(path)
    # Only these messages say that no classic check rule exists. A plain "Not Found" can also mean
    # that the token may not see the setting, so it stays an evidence gap.
    if response.status == HTTPStatus.NOT_FOUND and error_message(response.body) in {
        "Branch not protected",
        "Required status checks not enabled",
    }:
        return frozenset()
    node = Node.of(path, accepted(path, response))
    checks = frozenset(requirement(check, "app_id") for check in node.nodes("checks"))
    contexts = node.value.get("contexts")
    if not is_sequence(contexts):
        node.fail("contexts")
    bound = {check.name for check in checks}
    names = {CheckName(str(context)) for context in contexts}
    return checks | {Requirement(name, None) for name in names - bound}


def read_rules(read: Reader, repository: str, base: str) -> BaseRules:
    escaped = quote(base, safe="")
    rules = listed(read, f"repos/{repository}/rules/branches/{escaped}")
    requirements = read_protection(read, repository, escaped)
    approvals = 0
    for rule in rules:
        # The other rule types stay visible in `kinds`. GitHub reports their effect only as
        # `mergeable_state: blocked`.
        if rule.text("type") == "required_status_checks":
            checks = rule.node("parameters").nodes("required_status_checks")
            requirements |= {requirement(check, "integration_id") for check in checks}
        if rule.text("type") == "pull_request":
            count = rule.node("parameters").integer("required_approving_review_count")
            approvals = max(approvals, count)
    return BaseRules(requirements, approvals, tuple(sorted({rule.text("type") for rule in rules})))


class CheckState(StrEnum):
    PASSED = "PASSED"
    PENDING = "PENDING"
    FAILED = "FAILED"
    MISSING = "MISSING"


class RunStatus(StrEnum):
    QUEUED = "queued"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    WAITING = "waiting"
    REQUESTED = "requested"
    PENDING = "pending"


class Conclusion(StrEnum):
    SUCCESS = "success"
    SKIPPED = "skipped"
    NEUTRAL = "neutral"
    FAILURE = "failure"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"
    ACTION_REQUIRED = "action_required"
    STALE = "stale"
    STARTUP_FAILURE = "startup_failure"


class StatusState(StrEnum):
    SUCCESS = "success"
    PENDING = "pending"
    FAILURE = "failure"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class Check:
    """One check run or commit status. A commit status has no app and no suite in REST."""

    name: CheckName
    kind: Literal["check_run", "status"]
    app: AppId | None
    suite: int | None
    identifier: int
    state: CheckState


def conclusion_state(conclusion: Conclusion) -> CheckState:
    match conclusion:
        # GitHub's required-check rule accepts `successful`, `skipped`, and `neutral`. A job that
        # a condition skips therefore passes. A workflow that a path filter skips makes no run, so
        # its check is MISSING here. The rule:
        # https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches#require-status-checks-before-merging
        case Conclusion.SUCCESS | Conclusion.SKIPPED | Conclusion.NEUTRAL:
            return CheckState.PASSED
        case (
            Conclusion.FAILURE
            | Conclusion.CANCELLED
            | Conclusion.TIMED_OUT
            | Conclusion.ACTION_REQUIRED
            | Conclusion.STALE
            | Conclusion.STARTUP_FAILURE
        ):
            return CheckState.FAILED
        case _:
            assert_never(conclusion)


def run_state(node: Node) -> CheckState:
    status = node.member("status", RunStatus)
    match status:
        case RunStatus.COMPLETED:
            return conclusion_state(node.member("conclusion", Conclusion))
        case (
            RunStatus.QUEUED
            | RunStatus.IN_PROGRESS
            | RunStatus.WAITING
            | RunStatus.REQUESTED
            | RunStatus.PENDING
        ):
            return CheckState.PENDING
        case _:
            assert_never(status)


def status_state(state: StatusState) -> CheckState:
    match state:
        case StatusState.SUCCESS:
            return CheckState.PASSED
        case StatusState.PENDING:
            return CheckState.PENDING
        case StatusState.FAILURE | StatusState.ERROR:
            return CheckState.FAILED
        case _:
            assert_never(state)


@dataclass(frozen=True, slots=True)
class Attempt:
    """A check run with the times that can prove that a later run replaced it."""

    check: Check
    started: datetime | None
    completed: datetime | None

    def is_superseded_by(self, later: "Attempt") -> bool:
        """Say whether `later` can only be a re-run: it started after this one had ended."""
        return (
            self.check.state is not CheckState.PENDING
            and self.check.identifier < later.check.identifier
            and self.completed is not None
            and later.started is not None
            and self.completed <= later.started
        )


def attempt(node: Node, head: Sha) -> Attempt:
    if node.text("head_sha") != head:
        node.fail("head_sha")
    app, suite = node.optional_node("app"), node.optional_node("check_suite")
    check = Check(
        name=CheckName(node.text("name")),
        kind="check_run",
        app=None if app is None else AppId(app.integer("id")),
        suite=None if suite is None else suite.integer("id"),
        identifier=node.integer("id"),
        state=run_state(node),
    )
    return Attempt(check, node.optional_time("started_at"), node.optional_time("completed_at"))


def current_runs(attempts: Sequence[Attempt]) -> list[Check]:
    """Drop each run that a re-run replaced. Every run that stays must pass.

    A re-run adds a run with the same name to the same suite of the same app, and it can start
    only after the earlier attempt ended. Runs that overlap, or whose times prove no order, are
    concurrent jobs with one name, so all of them stay. A different suite is a different workflow
    run or app, and its result never replaces this one.
    """
    groups: dict[tuple[CheckName, AppId | None, int | None], list[Attempt]] = {}
    for item in attempts:
        key = (item.check.name, item.check.app, item.check.suite)
        groups.setdefault(key, []).append(item)
    return [
        item.check
        for group in groups.values()
        for item in group
        if not any(item.is_superseded_by(later) for later in group)
    ]


def read_checks(read: Reader, target: Target) -> list[Check]:
    commit = f"repos/{target.repository}/commits/{target.head}"
    # `filter=all`: this script, not the server, decides which runs a re-run replaced.
    runs = counted(read, f"{commit}/check-runs?filter=all", "check_runs")
    # This endpoint returns only the newest status of each context.
    statuses = counted(read, f"{commit}/status", "statuses")
    return current_runs([attempt(node, target.head) for node in runs]) + [
        Check(
            name=CheckName(node.text("context")),
            kind="status",
            app=None,
            suite=None,
            identifier=node.integer("id"),
            state=status_state(node.member("state", StatusState)),
        )
        for node in statuses
    ]


@dataclass(frozen=True, slots=True)
class RequiredCheck:
    name: CheckName
    app: AppId | None
    state: CheckState
    observed: tuple[Check, ...]


def evaluate(required: Requirement, checks: Sequence[Check]) -> RequiredCheck:
    """Combine every check and status with the required name; GitHub requires both kinds to pass.

    REST does not name the app of a commit status, so a status counts for an app-bound
    requirement. READY stays safe: GitHub enforces that binding itself and reports `blocked`.
    """
    observed = tuple(
        check
        for check in checks
        if check.name == required.name
        and (required.app is None or check.kind == "status" or check.app == required.app)
    )
    states = {check.state for check in observed}
    state = next(
        (item for item in (CheckState.FAILED, CheckState.PENDING) if item in states),
        CheckState.PASSED if observed else CheckState.MISSING,
    )
    return RequiredCheck(required.name, required.app, state, observed)


class ReviewState(StrEnum):
    APPROVED = "APPROVED"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    COMMENTED = "COMMENTED"
    DISMISSED = "DISMISSED"
    PENDING = "PENDING"


def is_decisive(state: ReviewState) -> bool:
    match state:
        case ReviewState.APPROVED | ReviewState.CHANGES_REQUESTED:
            return True
        case ReviewState.COMMENTED | ReviewState.DISMISSED | ReviewState.PENDING:
            return False
        case _:
            assert_never(state)


@dataclass(frozen=True, slots=True)
class Review:
    reviewer: str
    state: ReviewState
    association: str
    on_head: bool

    @property
    def counts_as_approval(self) -> bool:
        """GitHub counts approvals from people with write access; an outsider never has it."""
        return self.state is ReviewState.APPROVED and self.association in {
            "OWNER",
            "MEMBER",
            "COLLABORATOR",
        }


def read_reviews(read: Reader, target: Target) -> tuple[Review, ...]:
    """Keep the latest decisive review of each reviewer. GitHub returns chronological order."""
    latest: dict[str, Review] = {}
    for node in listed(read, f"repos/{target.repository}/pulls/{target.pull_request}/reviews"):
        state = node.member("state", ReviewState)
        if is_decisive(state):
            user = node.optional_node("user")
            # A deleted account has no user. Each such review then stands alone.
            reviewer = f"deleted-user-{node.integer('id')}" if user is None else user.text("login")
            on_head = node.optional_text("commit_id") == target.head
            association = node.text("author_association")
            latest[reviewer] = Review(reviewer, state, association, on_head)
    return tuple(latest.values())


# --- Decision ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Finding:
    type: Problem
    detail: str
    names: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Evidence:
    rules: BaseRules
    required: tuple[RequiredCheck, ...]
    others: tuple[Check, ...]
    reviews: tuple[Review, ...]


@dataclass(frozen=True, slots=True)
class Verdict:
    outcome: Outcome
    findings: tuple[Finding, ...]
    pull: PullRequest
    evidence: Evidence | None


def final_findings(pull: PullRequest, head: Sha) -> list[Finding]:
    """Find the facts that make every other read pointless."""
    found: list[Finding] = []
    if pull.head != head:
        found.append(Finding(Outcome.HEAD_MOVED, f"the pull request head is {pull.head}"))
    if pull.merged:
        found.append(Finding(Outcome.ALREADY_MERGED, "the pull request is merged"))
    elif pull.state is PullState.CLOSED:
        found.append(Finding(Outcome.CLOSED, "the pull request is closed and not merged"))
    return found


def pull_findings(pull: PullRequest) -> list[Finding]:
    found: list[Finding] = []
    if pull.draft or pull.mergeable_state is MergeState.DRAFT:
        found.append(Finding(Outcome.DRAFT, "the pull request is a draft"))
    if pull.mergeable is False or pull.mergeable_state is MergeState.DIRTY:
        found.append(Finding(Outcome.CONFLICTED, f"the head conflicts with {pull.base}"))
    elif pull.mergeable is None or pull.mergeable_state is MergeState.UNKNOWN:
        found.append(Finding(Outcome.MERGEABILITY_UNKNOWN, "GitHub is still computing the merge"))
    if pull.mergeable_state is MergeState.BEHIND:
        found.append(Finding(Outcome.BEHIND_BASE, f"a rule requires the latest {pull.base}"))
    return found


def check_findings(required: Sequence[RequiredCheck]) -> list[Finding]:
    if not required:
        detail = "no rule names a required check, and the caller named none"
        return [Finding(Outcome.NO_CHECKS, detail)]

    def names(state: CheckState) -> tuple[str, ...]:
        return tuple(sorted({check.name for check in required if check.state is state}))

    groups: tuple[tuple[Problem, str, tuple[str, ...]], ...] = (
        (Outcome.CHECKS_FAILED, "required checks did not pass", names(CheckState.FAILED)),
        (Outcome.CHECKS_MISSING, "required checks have no run here", names(CheckState.MISSING)),
        (Outcome.CHECKS_PENDING, "required checks are not finished", names(CheckState.PENDING)),
    )
    return [Finding(problem, detail, found) for problem, detail, found in groups if found]


def review_findings(reviews: Sequence[Review], needed: int) -> list[Finding]:
    objections = tuple(
        review.reviewer for review in reviews if review.state is ReviewState.CHANGES_REQUESTED
    )
    approvals = sum(review.counts_as_approval for review in reviews)
    found: list[Finding] = []
    if objections:
        detail = "a reviewer's latest decisive review requests changes"
        found.append(Finding(Outcome.CHANGES_REQUESTED, detail, objections))
    if approvals < needed:
        detail = f"{approvals} of {needed} required approvals"
        found.append(Finding(Outcome.REVIEW_REQUIRED, detail))
    return found


def conclude(findings: Sequence[Finding], pull: PullRequest, evidence: Evidence | None) -> Verdict:
    precedence = list(Outcome)
    ordered = tuple(sorted(findings, key=lambda finding: precedence.index(finding.type)))
    return Verdict(ordered[0].type if ordered else Outcome.READY, ordered, pull, evidence)


def judge(read: Reader, target: Target) -> Verdict:
    first = read_pull(read, target)
    if final := final_findings(first, target.head):
        return conclude(final, first, None)
    rules = read_rules(read, target.repository, first.base)
    checks = read_checks(read, target)
    reviews = read_reviews(read, target)
    # The second read closes the snapshot. A head that moved during the reads cannot pass, and
    # GitHub often finishes computing `mergeable` between the two reads.
    pull = read_pull(read, target)
    if final := final_findings(pull, target.head):
        return conclude(final, pull, None)
    if pull.base != first.base:
        detail = f"the base changed from {first.base} to {pull.base} during the reads"
        raise EvidenceError(Outcome.SNAPSHOT_CHANGED, detail)
    # A name from the caller covers every app, even when a rule binds that name to one app.
    named = {Requirement(name, None) for name in target.named_checks}
    requirements = sorted(rules.requirements | named, key=lambda item: (item.name, item.app or 0))
    required = tuple(evaluate(item, checks) for item in requirements)
    used = {check for item in required for check in item.observed}
    others = tuple(check for check in checks if check not in used)
    findings = [
        *pull_findings(pull),
        *check_findings(required),
        *review_findings(reviews, rules.approvals),
    ]
    if pull.mergeable_state is MergeState.BLOCKED and not findings:
        detail = "GitHub reports the merge as blocked, and no fact read here explains it"
        findings.append(Finding(Outcome.BLOCKED_BY_RULES, detail, rules.kinds))
    return conclude(findings, pull, Evidence(rules, required, others, reviews))


# --- Command ----------------------------------------------------------------------------------


def evidence_report(evidence: Evidence) -> dict[str, object]:
    return {
        "required_checks": [asdict(check) for check in evidence.required],
        "other_checks": [asdict(check) for check in evidence.others],
        "reviews": [asdict(review) for review in evidence.reviews],
        "required_approvals": evidence.rules.approvals,
        "rule_types": evidence.rules.kinds,
    }


def report(target: Target, verdict: Verdict) -> dict[str, object]:
    return {
        "schema_version": 1,
        "type": verdict.outcome,
        "repository": target.repository,
        "pull_request": target.pull_request,
        "head": target.head,
        "problems": [asdict(finding) for finding in verdict.findings],
        "observed": asdict(verdict.pull),
        **({} if verdict.evidence is None else evidence_report(verdict.evidence)),
    }


class Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        raise EvidenceError(Outcome.INVALID_ARGUMENTS, message)


def matching(pattern: str, meaning: str) -> Callable[[str], str]:
    def parse(value: str) -> str:
        if not re.fullmatch(pattern, value):
            message = f"expected {meaning}"
            raise argparse.ArgumentTypeError(message)
        return value

    return parse


class Arguments(argparse.Namespace):
    repo: str = ""
    pr: str = ""
    head: str = ""
    require: list[str] | None = None


def parse_target(argv: Sequence[str]) -> Target:
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    segment = r"(?!\.{1,2}(?:/|$))[A-Za-z0-9._-]+"
    options: tuple[tuple[str, str, str, str], ...] = (
        ("--repo", "OWNER/NAME", f"{segment}/{segment}", "OWNER/NAME"),
        ("--pr", "N", r"[1-9][0-9]*", "a pull request number"),
        ("--head", "FULL_SHA", r"[0-9a-f]{40}", "a full 40-character lowercase commit SHA"),
    )
    for flag, metavar, pattern, meaning in options:
        _ = parser.add_argument(
            flag, metavar=metavar, type=matching(pattern, meaning), required=True
        )
    _ = parser.add_argument(
        "--require",
        metavar="CHECK_NAME",
        nargs="+",
        action="extend",
        type=matching(r"(?s).*\S.*", "a check name"),
        help="a check that must pass, in addition to the checks that the base branch requires",
    )
    arguments = parser.parse_args(argv, namespace=Arguments())
    names = tuple(CheckName(name) for name in arguments.require or ())
    return Target(arguments.repo, int(arguments.pr), Sha(arguments.head), names)


def main(argv: Sequence[str], read: Reader = gh_read) -> int:
    subject: dict[str, object] = {}
    try:
        target = parse_target(argv)
        subject = {
            "repository": target.repository,
            "pull_request": target.pull_request,
            "head": target.head,
        }
        verdict = judge(read, target)
    except EvidenceError as error:
        print(
            json.dumps({"schema_version": 1, "type": error.gap, **subject, "detail": error.detail})
        )
        return exit_code(error.gap)
    print(json.dumps(report(target, verdict)))
    return exit_code(verdict.outcome)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
