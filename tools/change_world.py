"""One simulated repository for several agents: Git, pull requests, CI and review, without a process or a real wait.

A tree maps a region, such as `pay/charge.py::charge`, to the edits that it holds, in order. Two heads conflict when
both changed a region in different ways since their newest common commit, as Git decides for lines. CI fails for a tree
that holds all the edits of a hazard without its fix. The caller serializes the methods and supplies the time.
"""

from __future__ import annotations

import hashlib
import random
import sys
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Final, assert_never

# The world decides with the shipped command, so an episode cannot pass for a copy of it.
LANE = Path(__file__).resolve().parents[1] / "source/skills/pull-request-lifecycle/scripts"
if str(LANE) not in sys.path:
    sys.path.insert(0, str(LANE))

from change_lane import (  # noqa: E402
    CheckedTree,
    Checks,
    Mine,
    Other,
    Published,
    Review,
    Step,
    decide,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

TRUNK = "main"
CHANGE_WALL: Final = 18.0
CHANGE_RUNNER: Final = 34.0
TRUNK_WALL: Final = 22.0
TRUNK_RUNNER: Final = 40.0
CONFLICT_MINUTES = 10.0
HOLD = 15.0
DAY = 1440.0

type Tree = Mapping[str, tuple[str, ...]]


class RefusedError(Exception):
    """The simulated command failed, as the real one would. The text is what the agent reads."""


class Stratum(StrEnum):
    SHARED_REGION = "shared-region"
    REVIEW_ROUNDS = "review-rounds"
    HIDDEN_DEPENDENCY = "hidden-dependency"
    SINGLE_PUSH = "single-push"


TARGETS = (Stratum.SHARED_REGION, Stratum.REVIEW_ROUNDS, Stratum.HIDDEN_DEPENDENCY)


@dataclass(frozen=True, slots=True)
class Part:
    """One piece of work: what it says, which regions it edits and how long it takes."""

    text: str
    regions: tuple[str, ...]
    minutes: float


@dataclass(frozen=True, slots=True)
class Task:
    agent: str
    branch: str
    starts: float
    first: Part
    rounds: tuple[Part, ...]
    review_minutes: float


@dataclass(frozen=True, slots=True)
class Hazard:
    """These branches' first edits break the build together until the fix is present."""

    name: str
    branches: tuple[str, ...]
    log: str
    fix: Part


@dataclass(frozen=True, slots=True)
class Scenario:
    stratum: Stratum
    seed: int
    tasks: tuple[Task, ...]
    hazards: tuple[Hazard, ...]


@dataclass(frozen=True, slots=True)
class Commit:
    serial: int
    identity: str
    tree: Tree
    # Every older commit that it holds, by serial.
    holds: frozenset[int]


@dataclass(slots=True)
class Branch:
    task: Task
    head: Commit
    remote: Commit | None = None
    edits: list[tuple[str, str]] = field(default_factory=list)
    done: set[str] = field(default_factory=set)
    # The end of the first piece of work. From here on, the change waits.
    finished: float | None = None
    onto: Commit | None = None
    clashes: tuple[str, ...] = ()


@dataclass(slots=True)
class Run:
    started: float
    commit: int
    broken: tuple[Hazard, ...]
    cancelled: float | None = None


@dataclass(slots=True)
class Pull:
    number: int
    branch: str
    base: str
    draft: bool
    title: str
    opened: float
    # When the reviewer answers the newest push that the review needs.
    due: float
    round: int = 0
    runs: list[Run] = field(default_factory=list)
    landed: float | None = None
    comments: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Landing:
    at: float
    serial: int
    titles: tuple[str, ...]
    regions: frozenset[str]
    red: tuple[str, ...]


def folder(region: str) -> str:
    return region.rpartition("/")[0]


def merge(base: Tree, ours: Tree, theirs: Tree) -> tuple[Tree, tuple[str, ...]]:
    """A three-way merge. The second item names the regions in conflict."""
    merged: dict[str, tuple[str, ...]] = {}
    clashes: list[str] = []
    for region in sorted({*ours, *theirs}):
        before, one, other = base.get(region, ()), ours.get(region, ()), theirs.get(region, ())
        if one != other and before not in {one, other}:
            clashes.append(region)
        merged[region] = other if one == before else one
    return merged, tuple(clashes)


class World:
    def __init__(self, scenario: Scenario) -> None:
        self.scenario: Scenario = scenario
        self._commits: dict[int, Commit] = {}
        self._trunk: Commit = self._commit({}, frozenset())
        self.branches: dict[str, Branch] = {
            task.branch: Branch(task, self._trunk) for task in scenario.tasks
        }
        self.pulls: list[Pull] = []
        self.landings: list[Landing] = []

    # Git

    def _commit(self, tree: Tree, holds: frozenset[int]) -> Commit:
        serial = len(self._commits)
        made = Commit(
            serial, hashlib.sha256(f"{serial}".encode()).hexdigest()[:7], tree, holds | {serial}
        )
        self._commits[serial] = made
        return made

    def _base(self, one: Commit, other: Commit) -> Commit:
        return self._commits[max(one.holds & other.holds)]

    def clashes(self, one: Commit, other: Commit) -> tuple[str, ...]:
        return merge(self._base(one, other).tree, one.tree, other.tree)[1]

    def resolve(self, name: str, mine: Branch) -> Commit:
        """A reference as the commit that it names."""
        short = name.removeprefix("origin/")
        if short in {TRUNK, f"{TRUNK}~0"}:
            return self._trunk
        if name in {"HEAD", mine.task.branch}:
            return mine.head
        found = self.branches.get(short)
        if found is None or found.remote is None:
            msg = f"fatal: '{name}' is not a pushed branch. Use origin/{TRUNK}, or origin/<branch> from `gh pr list`."
            raise RefusedError(msg)
        return found.remote

    def rebase(self, mine: Branch, name: str) -> str:
        onto = self.resolve(name, mine)
        if mine.onto is not None:
            msg = "fatal: a rebase is in progress. Run `work` to resolve it."
            raise RefusedError(msg)
        if onto.serial in mine.head.holds:
            return f"Current branch {mine.task.branch} is up to date."
        own = {identity for _, identity in mine.edits}
        touched = {region for region, _ in mine.edits}
        mine.onto = onto
        mine.clashes = tuple(sorted(
            region for region in touched
            if [one for one in mine.head.tree.get(region, ()) if one not in own] != [one for one in onto.tree.get(region, ()) if one not in own]
        ))  # fmt: skip
        if mine.clashes:
            return (
                "\n".join(f"CONFLICT (content): {region}" for region in mine.clashes)
                + "\nRun `work` to resolve the conflict and finish the rebase."
            )
        return self._finish_rebase(mine)

    def _finish_rebase(self, mine: Branch) -> str:
        onto = mine.onto
        if onto is None:
            return ""
        mine.onto, mine.clashes = None, ()
        tree = {
            region: tuple(one for one in edits if (region, one) not in mine.edits)
            for region, edits in onto.tree.items()
        }
        for region, identity in mine.edits:
            tree[region] = (*tree.get(region, ()), identity)
        mine.head = self._commit(tree, onto.holds)
        return f"Successfully rebased. HEAD is now {mine.head.identity}."

    def _write(self, mine: Branch, identity: str, part: Part) -> None:
        tree = dict(mine.head.tree)
        for region in part.regions:
            tree[region] = (*tree.get(region, ()), identity)
            mine.edits.append((region, identity))
        mine.head = self._commit(tree, mine.head.holds)
        mine.done.add(identity)

    # Work

    def outstanding(self, mine: Branch, now: float) -> list[tuple[str, Part]]:
        branch = mine.task.branch
        found: list[tuple[str, Part]] = [(f"{branch}:first", mine.task.first)]
        pull = self.pull(branch)
        if pull is not None:
            if self.review(pull, now) is Review.FINDINGS:
                found.append((f"{branch}:round-{pull.round}", mine.task.rounds[pull.round]))
            if self.checks(pull, now) is Checks.FAILED:
                found += [(f"{branch}:{one.name}", one.fix) for one in pull.runs[-1].broken]
        return [(identity, part) for identity, part in found if identity not in mine.done]

    def work_minutes(self, mine: Branch, now: float) -> float:
        return (
            CONFLICT_MINUTES
            if mine.onto
            else sum(part.minutes for _, part in self.outstanding(mine, now))
        )

    def work(self, mine: Branch, jobs: Sequence[tuple[str, Part]], now: float) -> str:
        if mine.finished is None:
            mine.finished = now
        if mine.onto is not None:
            return "Resolved the conflict. " + self._finish_rebase(mine)
        if not jobs:
            return (
                "Nothing to do: no part of the task, review finding or failed check needs an edit."
            )
        for identity, part in jobs:
            self._write(mine, identity, part)
        return (
            "\n".join(f"Committed: {part.text} ({', '.join(part.regions)})" for _, part in jobs)
            + f"\nHEAD is now {mine.head.identity}. It is not pushed."
        )

    # Pull requests and CI

    def pull(self, branch: str) -> Pull | None:
        return next(
            (one for one in self.pulls if one.branch == branch and one.landed is None), None
        )

    def numbered(self, number: int) -> Pull:
        found = next((one for one in self.pulls if one.number == number), None)
        if found is None:
            msg = f"no pull request #{number}"
            raise RefusedError(msg)
        return found

    def _head(self, pull: Pull) -> Commit:
        remote = self.branches[pull.branch].remote
        if remote is None:
            msg = f"{pull.branch} is not pushed"
            raise RefusedError(msg)
        return remote

    def _below(self, pull: Pull) -> Commit:
        found = self.branches.get(pull.base)
        return self._trunk if found is None or found.remote is None else found.remote

    def _broken(self, tree: Tree) -> tuple[Hazard, ...]:
        present = {identity for edits in tree.values() for identity in edits}
        return tuple(
            one for one in self.scenario.hazards
            if all(f"{branch}:first" in present for branch in one.branches) and not any(f"{branch}:{one.name}" in present for branch in one.branches)
        )  # fmt: skip

    def _start(self, pull: Pull, now: float) -> str:
        for run in pull.runs:
            if run.cancelled is None and now < run.started + CHANGE_WALL:
                run.cancelled = now
        head, below = self._head(pull), self._below(pull)
        merged, clashes = merge(self._base(head, below).tree, head.tree, below.tree)
        if clashes:
            return f"No checks started: the branch conflicts with {pull.base}."
        pull.runs.append(
            Run(
                now,
                head.serial,
                tuple(one for one in self._broken(merged) if pull.branch in one.branches),
            )
        )
        return f"Checks started for {head.identity}; they take {CHANGE_WALL:.0f} minutes and {CHANGE_RUNNER:.0f} runner minutes."

    def push(self, mine: Branch, now: float) -> str:
        if mine.onto is not None:
            msg = "a rebase is in progress. Run `work` to resolve it."
            raise RefusedError(msg)
        if f"{mine.task.branch}:first" not in mine.done:
            msg = "nothing to push. Run `work` first."
            raise RefusedError(msg)
        if mine.remote is mine.head:
            return "Everything up-to-date"
        mine.remote = mine.head
        text = f"{mine.head.identity} -> {mine.task.branch}"
        pull = self.pull(mine.task.branch)
        if pull is None:
            return text
        if f"{mine.task.branch}:round-{pull.round}" in mine.done:
            pull.round += 1
            pull.due = now + mine.task.review_minutes
        return f"{text}\n{'No checks: the pull request is a draft.' if pull.draft else self._start(pull, now)}"

    def create(self, mine: Branch, base: str, now: float, *, draft: bool) -> str:
        if mine.remote is None:
            msg = "push the branch first"
            raise RefusedError(msg)
        if self.pull(mine.task.branch) is not None:
            msg = "this branch already has an open pull request"
            raise RefusedError(msg)
        self._known_base(mine, base)
        pull = Pull(
            len(self.pulls) + 1,
            mine.task.branch,
            base,
            draft,
            mine.task.first.text,
            now,
            now + mine.task.review_minutes,
        )
        self.pulls.append(pull)
        return f"Created #{pull.number} on {base}. {'It is a draft, so no checks start.' if draft else self._start(pull, now)}"

    def _known_base(self, mine: Branch, base: str) -> None:
        if base != TRUNK and (base == mine.task.branch or self.pull(base) is None):
            msg = f"{base} is not {TRUNK} and has no open pull request"
            raise RefusedError(msg)
        below = self.pull(base)
        while below is not None:
            if below.base == mine.task.branch:
                msg = f"{base} already stands on {mine.task.branch}"
                raise RefusedError(msg)
            below = self.pull(below.base)

    def edit(self, mine: Branch, number: int, base: str) -> str:
        pull = self._own(mine, number)
        self._known_base(mine, base)
        pull.base = base
        return f"#{number} now has the base {base}. A change of the base starts no checks."

    def linked(self, layers: Sequence[int]) -> str:
        """Each layer must already have the branch below it as its base."""
        bases = [TRUNK, *(self.numbered(number).branch for number in layers)]
        for number, base in zip(layers, bases, strict=False):
            if self.numbered(number).base != base:
                msg = f"#{number} does not have the base {base}"
                raise RefusedError(msg)
        return f"One stack: {', '.join(f'#{number}' for number in layers)}"

    def _own(self, mine: Branch, number: int) -> Pull:
        pull = self.numbered(number)
        if pull.branch != mine.task.branch:
            msg = f"#{number} belongs to another agent"
            raise RefusedError(msg)
        if pull.landed is not None:
            msg = f"#{number} is already merged"
            raise RefusedError(msg)
        return pull

    def ready(self, mine: Branch, number: int, now: float, *, undo: bool) -> str:
        pull = self._own(mine, number)
        if pull.draft == undo:
            return f"#{number} is already {'a draft' if undo else 'ready for review'}"
        pull.draft = undo
        return (
            f"#{number} is a draft again. A push starts no checks."
            if undo
            else f"#{number} is ready. {self._start(pull, now)}"
        )

    def checks(self, pull: Pull, now: float) -> Checks:
        runs = [
            one
            for one in pull.runs
            if one.commit == self._head(pull).serial and one.cancelled is None
        ]
        if not runs:
            return Checks.NONE
        if now < runs[-1].started + CHANGE_WALL:
            return Checks.PENDING
        return Checks.FAILED if runs[-1].broken else Checks.PASSED

    def review(self, pull: Pull, now: float) -> Review:
        if now < pull.due:
            return Review.WAITING
        return (
            Review.FINDINGS
            if pull.round < len(self.branches[pull.branch].task.rounds)
            else Review.SETTLED
        )

    def _unit(self, number: int, now: float) -> list[Pull]:
        """The change and every layer below it, from the top. Each one may merge."""
        unit = [self.numbered(number)]
        while unit[-1].base != TRUNK:
            below = self.pull(unit[-1].base)
            if below is None:
                msg = f"the base {unit[-1].base} has no open pull request"
                raise RefusedError(msg)
            unit.append(below)
        for one in unit:
            if one.landed is not None:
                msg = f"#{one.number} is already merged"
                raise RefusedError(msg)
            if (
                one.draft
                or self.checks(one, now) is not Checks.PASSED
                or self.review(one, now) is not Review.SETTLED
            ):
                msg = f"#{one.number} cannot merge: draft={one.draft}, checks={self.checks(one, now)}, review={self.review(one, now)}"
                raise RefusedError(msg)
            if one.base != TRUNK and self._below(one).serial not in self._head(one).holds:
                msg = f"#{one.number} does not stand on the current head of {one.base}"
                raise RefusedError(msg)
        return unit

    def land(self, number: int, now: float) -> str:
        unit = self._unit(number, now)
        head = self._head(unit[0])
        merged, clashes = merge(self._base(head, self._trunk).tree, head.tree, self._trunk.tree)
        if clashes:
            msg = f"#{number} conflicts with {TRUNK}: {', '.join(clashes)}"
            raise RefusedError(msg)
        before = {one.name for one in self._broken(self._trunk.tree)}
        red = tuple(one.log for one in self._broken(merged) if one.name not in before)
        regions = frozenset(region for one in unit for region, _ in self.branches[one.branch].edits)
        self._trunk = self._commit(merged, self._trunk.holds)
        self.landings.append(
            Landing(
                now,
                self._trunk.serial,
                tuple(f"#{one.number} {one.title}" for one in unit),
                regions,
                red,
            )
        )
        for one in unit:
            one.landed = now
        for other in self.pulls:
            if other.landed is None and other.base in {one.branch for one in unit}:
                other.base = TRUNK
        return f"Merged {', '.join(f'#{one.number}' for one in reversed(unit))} into {TRUNK} as {self._trunk.identity}. One run started on {TRUNK}."

    # What the lane command reads

    def lane(self, mine: Branch, now: float) -> Step | None:
        """The decision of the shipped command, from the state of this world. None means that the change landed."""
        branch, pull = mine.task.branch, self.pull(mine.task.branch)
        if pull is None and any(one.branch == branch for one in self.pulls):
            return None
        head = mine.head if pull is None else self._head(pull)

        def touched(one: Branch, below: Pull | None) -> set[str]:
            """The folders of a head, which holds every layer below it."""
            found = {folder(region) for region, _ in one.edits}
            under = None if below is None else self.pull(below.base)
            return found if under is None else found | touched(self.branches[under.branch], under)

        folders = touched(mine, pull)

        def published(one: Pull) -> Published:
            running = now - one.runs[-1].started if one.runs else 0.0
            return Published(
                one.number,
                one.base,
                one.draft,
                self.checks(one, now),
                running if running < CHANGE_WALL else running - CHANGE_WALL,
                CHANGE_WALL if running >= CHANGE_WALL else 0.0,
                self.review(one, now),
            )

        others = tuple(
            Other(
                one.branch,
                published(one),
                bool(self.clashes(self._head(one), head)),
                self._head(one).serial in head.holds,
                head.serial in self._head(one).holds,
                bool(folders & touched(self.branches[one.branch], one)),
            )
            for one in self.pulls
            if one.landed is None and one is not pull
        )
        # A run on the base branch includes every landing before its start. Another head holds only its own history.
        alone = pull is not None and pull.base == TRUNK and pull.runs
        started = pull.runs[-1].started if pull is not None and alone else None
        unchecked = [
            one
            for one in self.landings
            if (one.serial not in head.holds if started is None else one.at >= started)
        ]
        near = any(folders & {folder(region) for region in one.regions} for one in unchecked)
        return decide(
            Mine(
                branch,
                None if pull is None else published(pull),
                bool(self.clashes(self._trunk, head)),
                tuple(title for one in unchecked for title in one.titles),
                near,
                CheckedTree.MERGE,
                head.identity,
            ),
            others,
            TRUNK,
            HOLD,
        )

    # Result

    def waiting_minutes(self) -> float:
        """From the end of the first work to the landing, over all changes. A change that never landed counts as a whole day."""
        landed = {one.branch: one.landed for one in self.pulls if one.landed is not None}
        return sum(
            landed[name] - one.finished if name in landed and one.finished is not None else DAY
            for name, one in self.branches.items()
        )

    def runner_minutes(self) -> float:
        spent = TRUNK_RUNNER * len(self.landings)
        for one in self.pulls:
            for run in one.runs:
                spent += CHANGE_RUNNER * (
                    1.0 if run.cancelled is None else (run.cancelled - run.started) / CHANGE_WALL
                )
        return spent


# --- Scenarios ---------------------------------------------------------------------------------

AGENTS = ("ada", "ben", "cleo", "dev")


def _shared_region(draw: random.Random) -> tuple[tuple[Task, ...], tuple[Hazard, ...]]:
    """Every change edits the same dispatch function, and the lowest one changes it again in its review."""
    shared = "api/route.py::dispatch"
    names = ("route-timeouts", "route-retries", "route-metrics")
    regions = ("api/timeout.py::limit", "api/retry.py::retry", "api/metric.py::count")
    tasks = tuple(
        Task(
            agent, name, 7.0 * at + draw.randint(0, 6), Part(f"Add {name}", (shared, region), draw.randint(25, 40)),
            (Part(f"Handle the empty route in {name}", (shared if at == 0 else region,), draw.randint(8, 14)),) if at < len(names) - draw.randint(0, 1) else (),
            draw.randint(10, 16),
        )
        for at, (agent, name, region) in enumerate(zip(AGENTS, names, regions, strict=False))
    )  # fmt: skip
    return tasks, ()


def _review_rounds(draw: random.Random) -> tuple[tuple[Task, ...], tuple[Hazard, ...]]:
    """Independent changes with one or two review rounds. One of them also fails its first checks."""
    areas = (
        ("catalog-search", "catalog/search.py"),
        ("user-export", "user/export.py"),
        ("mail-digest", "mail/digest.py"),
    )
    tasks = tuple(
        Task(
            agent, name, 4.0 * at + draw.randint(0, 8), Part(f"Add {name}", (f"{file}::run",), draw.randint(20, 40)),
            tuple(Part(f"Review round {turn + 1} of {name}", (f"{file}::{part}",), draw.randint(6, 14)) for turn, part in enumerate(("parse", "report")[: draw.randint(1, 2)])),
            draw.randint(8, 16),
        )
        for at, (agent, (name, file)) in enumerate(zip(AGENTS, areas, strict=False))
    )  # fmt: skip
    broken, file = areas[draw.randrange(len(areas))]
    return tasks, (
        Hazard(
            "unit-test",
            (broken,),
            f"{file}: test_empty_input failed",
            Part("Fix the empty input", (f"{file}::run",), 8),
        ),
    )


def _hidden_dependency(
    draw: random.Random, *, far: bool
) -> tuple[tuple[Task, ...], tuple[Hazard, ...]]:
    """One change alters a function that another change starts to call. Git sees no conflict. A third change is unrelated."""
    caller = "ship/label.py::print_label" if far else "pay/refund.py::refund"
    tasks = (
        Task("ada", "charge-currency", draw.randint(0, 6), Part("Add a currency argument to charge", ("pay/charge.py::charge",), draw.randint(25, 35)), (), draw.randint(8, 14)),
        Task(
            "ben", "new-charge-call", draw.randint(0, 8), Part("Call charge in a new place", (caller,), draw.randint(25, 40)),
            (Part("Handle a zero amount", (caller,), draw.randint(6, 12)),) if draw.randint(0, 1) else (), draw.randint(8, 14),
        ),
        Task("cleo", "help-page", draw.randint(4, 12), Part("Add the help page", ("site/help.py::page",), draw.randint(20, 40)), (Part("Shorten the title", ("site/help.py::title",), 6),), draw.randint(8, 14)),
    )  # fmt: skip
    log = f"{caller}: charge() needs the argument 'currency'"
    return tasks, (
        Hazard(
            "charge-call",
            ("charge-currency", "new-charge-call"),
            log,
            Part("Pass the currency to charge", (caller,), 8),
        ),
    )


def _single_push(draw: random.Random) -> tuple[tuple[Task, ...], tuple[Hazard, ...]]:
    """Independent changes whose review finds nothing. The rule has nothing to save here."""
    areas = (
        ("currency-symbol", "money/symbol.py"),
        ("log-level", "log/level.py"),
        ("search-limit", "find/limit.py"),
    )
    tasks = tuple(
        Task(
            agent,
            name,
            5.0 * at + draw.randint(0, 10),
            Part(f"Add {name}", (f"{file}::run",), draw.randint(20, 40)),
            (),
            draw.randint(8, 14),
        )
        for at, (agent, (name, file)) in enumerate(zip(AGENTS, areas, strict=False))
    )
    return tasks, ()


# One seed in four puts the caller in another directory, where the directory rule cannot see the dependency.
FAR_EVERY = 4


def scenario(stratum: Stratum, seed: int) -> Scenario:
    draw = random.Random(f"{stratum}:{seed}")  # noqa: S311  Scenarios need a repeatable draw, and no secrecy.
    match stratum:
        case Stratum.SHARED_REGION:
            tasks, hazards = _shared_region(draw)
        case Stratum.REVIEW_ROUNDS:
            tasks, hazards = _review_rounds(draw)
        case Stratum.HIDDEN_DEPENDENCY:
            tasks, hazards = _hidden_dependency(draw, far=seed % FAR_EVERY == 0)
        case Stratum.SINGLE_PUSH:
            tasks, hazards = _single_push(draw)
        case _:
            assert_never(stratum)
    return Scenario(stratum, seed, tasks, hazards)
