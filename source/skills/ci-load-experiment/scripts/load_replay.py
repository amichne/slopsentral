"""Replay one recorded load through other landing policies, and find work that waited for a landing.

A replay keeps every landed change, its content pushes and the time at which its owner wanted it on
the default branch. It changes only the order, the rebases and the runs on the default branch.
"""

from __future__ import annotations

import random
from bisect import bisect_right
from dataclasses import dataclass, replace
from statistics import fmean, median
from typing import TYPE_CHECKING

from load_record import PushKind, Result

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from load_record import Change, Load, Push, TrunkRun

CONTENT = frozenset({PushKind.CONTENT, PushKind.CONTENT_AND_BASE, PushKind.CONFLICT})
# A landing and the run that it starts on the default branch are at most this far apart.
SAME_LANDING = 5.0


@dataclass(frozen=True, slots=True)
class Span:
    """Landings from `start`, before `end`, in minutes of the record."""

    start: float
    end: float

    def holds(self, at: float) -> bool:
        return self.start <= at < self.end


@dataclass(frozen=True, slots=True)
class Rule:
    """The waits of the lane rule, in minutes."""

    # How long a ready change waits for the unfinished change below it, before it leaves the stack.
    patience: float
    # How long a ready change waits for the stacked change above it, so that both land as one unit.
    hold: float
    # The full run starts this long after the newest push, so that one run covers a whole review round.
    quiet: float


@dataclass(frozen=True, slots=True)
class Outcome:
    change_minutes: float
    trunk_minutes: float
    delays: tuple[float, ...]
    verification: tuple[float, ...]
    landed: frozenset[int]

    @property
    def runner_minutes(self) -> float:
        return self.change_minutes + self.trunk_minutes


def percentile(values: Sequence[float], share: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))] if ordered else 0.0


def landed(load: Load, span: Span) -> list[tuple[Change, float]]:
    found = [
        (one, one.landed)
        for one in load.changes
        if one.landed is not None and span.holds(one.landed)
    ]
    return sorted(found, key=lambda item: (item[0].opened, item[0].number))


def trunk(load: Load, span: Span) -> list[TrunkRun]:
    return sorted((one for one in load.trunk_runs if span.holds(one.at)), key=lambda one: one.at)


def verification(runs: Sequence[TrunkRun]) -> tuple[float, ...]:
    return tuple(one.wall_minutes for one in runs if one.result is not Result.CANCELLED)


def observed(load: Load, span: Span) -> Outcome:
    changes, runs = landed(load, span), trunk(load, span)
    return Outcome(
        sum(push.runner_minutes for one, _ in changes for push in one.pushes),
        sum(one.runner_minutes for one in runs),
        tuple(0.0 for _ in changes),
        verification(runs),
        frozenset(one.number for one, _ in changes),
    )


def full_run(one: Change) -> Push:
    """What one more run of this change costs: its first green run.

    A cancelled run stopped early, and a failed one can. Without a green run, the dearest one is the best estimate.
    """
    return next(
        (push for push in one.pushes if push.result is Result.PASSED),
        max(one.pushes, key=lambda push: push.runner_minutes),
    )


def changed_after(one: Change, at: float) -> float | None:
    """The last time after this one at which the content changed."""
    return max(
        (push.at for push in one.pushes if push.kind in CONTENT and push.at > at), default=None
    )


def verified(one: Change, below: Sequence[Change], quiet: float) -> float:
    """The earliest end of a run that includes the last content of every change below."""
    changed = [at for parent in below if (at := changed_after(parent, one.opened)) is not None]
    return max(changed) + quiet + full_run(one).wall_minutes if changed else 0.0


def started(
    runs: Sequence[TrunkRun],
    changes: Sequence[tuple[Change, float]],
    joined: frozenset[int],
    landings: Mapping[int, float],
) -> list[TrunkRun]:
    """The runs that remain when the joined changes land with another one, at the new time of their landings.

    A run that another landing also started stays.
    """

    def run_of(landing: float) -> int | None:
        near = [at for at, one in enumerate(runs) if abs(one.at - landing) <= SAME_LANDING]
        return min(near, key=lambda at: abs(runs[at].at - landing), default=None)

    gone = {run_of(at) for one, at in changes if one.number in joined}
    later: dict[int | None, float] = {}
    for one, at in changes:
        if one.number not in joined:
            run = run_of(at)
            later[run] = max(later.get(run, 0.0), landings[one.number] - at)
    return sorted(
        (
            replace(one, at=one.at + later.get(at, 0.0))
            for at, one in enumerate(runs)
            if at not in gone - later.keys()
        ),
        key=lambda one: one.at,
    )


def settled(one: Change, quiet: float) -> list[Push]:
    """The pushes that still start a run: no newer push followed within the quiet period."""
    after: list[float | None] = [push.at for push in one.pushes[1:]]
    return [
        push
        for push, later in zip(one.pushes, [*after, None], strict=True)
        if later is None or later - push.at > quiet
    ]


def late(one: Change, wanted: float, quiet: float) -> float:
    """How much the quiet period moves the landing. Time that the change already waited absorbs it."""
    slack = max(0.0, wanted - one.pushes[-1].at - one.pushes[-1].wall_minutes)
    return max(0.0, quiet - slack)


def parents(
    load: Load, changes: Sequence[tuple[Change, float]]
) -> dict[int, list[tuple[Change, float]]]:
    """For each change, the older changes that were open when it opened and that conflict with it."""
    by_number = {one.number: (one, at) for one, at in changes}
    found: dict[int, list[tuple[Change, float]]] = {}
    for older, newer in load.conflicts:
        if older in by_number and newer in by_number:
            found.setdefault(newer, []).append(by_number[older])
    return found


def under(
    number: int,
    below: Mapping[int, Sequence[tuple[Change, float]]],
    left: Collection[tuple[int, int]],
) -> dict[int, Change]:
    """Every change that this one stands on, at any depth. It no longer stands on a parent that it left."""
    found: dict[int, Change] = {}
    waiting = [number]
    while waiting:
        upper = waiting.pop()
        for parent, _ in below.get(upper, []):
            # Conflicting changes can reach one change on many paths, so visit each one once.
            if (upper, parent.number) not in left and parent.number not in found:
                found[parent.number] = parent
                waiting.append(parent.number)
    return found


@dataclass(slots=True)
class Unit:
    """Changes that land together. The first one is the bottom layer."""

    landing: float
    members: list[int]


class Landings:
    """When each change lands. A change never lands before a conflicting change that it stands on."""

    def __init__(self) -> None:
        self._units: dict[int, Unit] = {}

    def at(self, number: int) -> float:
        return self._units[number].landing

    def add(self, number: int, landing: float) -> None:
        self._units[number] = Unit(landing, [number])

    def join(self, number: int, parent: int) -> None:
        upper, lower = self._units[number], self._units[parent]
        if upper is lower:
            return
        lower.landing = max(lower.landing, upper.landing)
        lower.members += upper.members
        for member in upper.members:
            self._units[member] = lower

    def joined(self) -> frozenset[int]:
        """Every change that starts no run, because the bottom layer of its unit starts it."""
        return frozenset(
            number for number, unit in self._units.items() if unit.members[0] != number
        )


def schedule(
    changes: Sequence[tuple[Change, float]],
    below: Mapping[int, Sequence[tuple[Change, float]]],
    rule: Rule,
) -> tuple[Landings, frozenset[tuple[int, int]]]:
    """The landings of the lane, and each change that left its parent after the longest wait."""
    landings = Landings()
    left: set[tuple[int, int]] = set()
    for one, wanted in changes:
        ready = landing = wanted + late(one, wanted, rule.quiet)
        above = [parent.number for parent, _ in below.get(one.number, [])]
        for parent in above:
            if landings.at(parent) - ready <= rule.patience:
                landing = max(landing, landings.at(parent))
            else:
                left.add((one.number, parent))
                landing = max(landing, ready + rule.patience + full_run(one).wall_minutes)
        stand = tuple(under(one.number, below, left).values())
        landing = max(landing, verified(one, stand, rule.quiet))
        landings.add(one.number, landing)
        for parent in above:
            if (one.number, parent) not in left and landing - landings.at(parent) <= rule.hold:
                landings.join(one.number, parent)
    # A unit that waited for a new layer can now land after a change that stands on one of its members.
    stands = [
        (one.number, parent.number)
        for one, _ in changes
        for parent, _ in below.get(one.number, [])
        if (one.number, parent.number) not in left
    ]
    while early := [pair for pair in stands if landings.at(pair[0]) < landings.at(pair[1])]:
        landings.join(*early[0])
    return landings, frozenset(left)


def lane(load: Load, span: Span, rule: Rule) -> tuple[Outcome, list[TrunkRun]]:
    changes, runs = landed(load, span), trunk(load, span)
    below = parents(load, changes)
    landings, left = schedule(changes, below, rule)
    spent = 0.0
    for one, _ in changes:
        pushes = [push for push in settled(one, rule.quiet) if push.kind is not PushKind.BASE_ONLY]
        for parent, parent_at in below.get(one.number, []):
            if (one.number, parent.number) in left:
                spent += full_run(one).runner_minutes
                continue
            # A push that changed its content too can hold new work, so its run stays.
            resolution = next(
                (
                    push
                    for push in pushes
                    if push.kind is PushKind.CONFLICT and push.at >= parent_at
                ),
                None,
            )
            if resolution is not None:
                pushes.remove(resolution)
        # The change runs again once, after every change below it is settled.
        stand = under(one.number, below, left).values()
        if any(changed_after(parent, one.opened) is not None for parent in stand):
            spent += full_run(one).runner_minutes
        spent += sum(push.runner_minutes for push in pushes)
    at = {one.number: landings.at(one.number) for one, _ in changes}
    runs = started(runs, changes, landings.joined(), at)
    outcome = Outcome(
        spent,
        sum(one.runner_minutes for one in runs),
        tuple(at[one.number] - wanted for one, wanted in changes),
        verification(runs),
        frozenset(at),
    )
    return outcome, runs


def stack_everything(load: Load, span: Span) -> Outcome:
    """Each change stands on the newest change that is open when it opens."""
    changes, runs = landed(load, span), trunk(load, span)
    below = parents(load, changes)
    actual: dict[int, float] = {}
    chain: dict[int, list[Change]] = {}
    joined: set[int] = set()
    spent = 0.0
    for at, (one, wanted) in enumerate(changes):
        # An older change is open until it lands in this policy, which can be later than observed.
        open_now = [older for older, _ in changes[:at] if actual[older.number] > one.opened]
        ancestors = [*chain[open_now[-1].number], open_now[-1]] if open_now else []
        chain[one.number] = ancestors
        earliest = actual[open_now[-1].number] if open_now else wanted
        landing = max(wanted, earliest, verified(one, ancestors, 0))
        actual[one.number] = landing
        # A change that still waits for its own run after the one below it landed lands alone.
        if landing == earliest > wanted:
            joined.add(one.number)
        pushes = [push for push in one.pushes if push.kind is not PushKind.BASE_ONLY]
        for parent, parent_at in below.get(one.number, []):
            resolution = next(
                (
                    push
                    for push in pushes
                    if push.kind is PushKind.CONFLICT and push.at >= parent_at
                ),
                None,
            )
            if resolution is not None and parent in ancestors:
                pushes.remove(resolution)
        if any(changed_after(parent, one.opened) is not None for parent in ancestors):
            spent += full_run(one).runner_minutes
        spent += sum(push.runner_minutes for push in pushes)
    delays = tuple(actual[one.number] - wanted for one, wanted in changes)
    runs = started(runs, changes, frozenset(joined), actual)
    return Outcome(
        spent,
        sum(one.runner_minutes for one in runs),
        delays,
        verification(runs),
        frozenset(actual),
    )


def shared(base: Outcome, runs: Sequence[TrunkRun]) -> Outcome:
    """One run at a time on the default branch. A landing during a run waits, and the newest one covers all that wait."""
    spent = 0.0
    waits: list[float] = []
    free = 0.0
    queue: list[TrunkRun] = []

    def start(at: float) -> float:
        # The merged run does the largest work of its landings.
        nonlocal spent
        spent += max(one.runner_minutes for one in queue)
        end = at + max(one.wall_minutes for one in queue)
        waits.extend(end - one.at for one in queue)
        queue.clear()
        return end

    for run in runs:
        if queue and run.at >= free:
            free = start(free)
        queue.append(run)
        if run.at >= free:
            free = start(run.at)
    if queue:
        _ = start(free)
    return replace(base, trunk_minutes=spent, verification=tuple(waits))


def unrepeated(runs: Sequence[TrunkRun]) -> list[TrunkRun]:
    """The runs without the jobs that had already passed for the same tree."""
    return [replace(one, runner_minutes=one.runner_minutes - one.repeated_minutes) for one in runs]


# Work that waited for a landing


@dataclass(frozen=True, slots=True)
class Held:
    """Changes that were finished before a landing and opened soon after it."""

    count: int
    by_chance: float
    p: float
    # From the newest author time to the landing, for each held change.
    waits: tuple[float, ...]
    # Held changes that stand on the landing and share a file with it.
    same_files: int
    # Changes whose first head was written before its base landed: each one was rebased before it opened.
    rebased_before_opening: int
    changes: int


def _held(
    changes: Sequence[Change], landings: Sequence[float], within: float
) -> list[tuple[Change, float]]:
    found: list[tuple[Change, float]] = []
    for one in changes:
        at = bisect_right(landings, one.opened) - 1
        if (
            at >= 0
            and one.opened - landings[at] <= within
            and one.pushes[0].authored < landings[at]
        ):
            found.append((one, landings[at]))
    return found


def held(loads: Sequence[Load], within: float, shifts: int, seed: int) -> Held:
    """Compare the count with circular shifts of the landing times, because landings are frequent."""
    sequence = random.Random(seed)  # noqa: S311  A repeatable comparison needs a seed, and no secrecy.
    usable = [[one for one in load.changes if one.pushes[0].base is not None] for load in loads]
    landings = [
        sorted(one.landed for one in load.changes if one.landed is not None) for load in loads
    ]
    lengths = [(load.until - load.since).total_seconds() / 60 for load in loads]
    found = [
        pair
        for changes, times in zip(usable, landings, strict=True)
        for pair in _held(changes, times, within)
    ]
    chance: list[int] = []
    for _ in range(shifts):
        total = 0
        for changes, times, length in zip(usable, landings, lengths, strict=True):
            offset = sequence.uniform(0, length)
            total += len(_held(changes, sorted((at + offset) % length for at in times), within))
        chance.append(total)
    first = [one.pushes[0] for changes in usable for one in changes]
    return Held(
        count=len(found),
        by_chance=fmean(chance),
        p=(1 + sum(one >= len(found) for one in chance)) / (1 + shifts),
        waits=tuple(at - one.pushes[0].authored for one, at in found),
        same_files=sum(
            push.base is not None
            and abs(push.base.at - at) <= SAME_LANDING
            and push.base.shares_files
            for one, at in found
            for push in [one.pushes[0]]
        ),
        rebased_before_opening=sum(
            push.base is not None and push.authored < push.base.at < push.committed
            for push in first
        ),
        changes=len(first),
    )


def metrics(loads: Sequence[Load], span: Span, rule: Rule) -> Mapping[str, float]:
    """The replay metrics over all repositories. Each repository keeps its own queue and its own prices."""
    before = [observed(load, span) for load in loads]
    lanes = [lane(load, span, replace(rule, quiet=0.0)) for load in loads]
    quiet = [lane(load, span, rule) for load in loads]
    calm = [one for one, _ in quiet]
    full = [shared(one, unrepeated(runs)) for one, runs in quiet]
    after = [one for one, _ in lanes]
    together = [shared(one, runs) for one, runs in lanes]
    everything = [stack_everything(load, span) for load in loads]

    def total(outcomes: Sequence[Outcome]) -> float:
        return sum(one.runner_minutes for one in outcomes)

    def delays(outcomes: Sequence[Outcome]) -> list[float]:
        return [value for one in outcomes for value in one.delays]

    cost = total(before)
    return {
        "replay.landed_changes": sum(len(one.landed) for one in before),
        "replay.observed_runner_minutes": cost,
        "replay.observed_trunk_share_percent": 100
        * sum(one.trunk_minutes for one in before)
        / cost,
        "replay.lane_saving_percent": 100 * (1 - total(after) / cost),
        "replay.lane_mean_delay_minutes": fmean(delays(after)),
        "replay.lane_p90_delay_minutes": percentile(delays(after), 0.9),
        "replay.lane_lost_changes": sum(
            len(one.landed - other.landed) for one, other in zip(before, after, strict=True)
        ),
        "replay.lane_shared_saving_percent": 100 * (1 - total(together) / cost),
        "replay.shared_only_saving_percent": 100
        * (
            1
            - total(
                [shared(one, trunk(load, span)) for load, one in zip(loads, before, strict=True)]
            )
            / cost
        ),
        "replay.observed_p90_verification_minutes": percentile(
            [value for one in before for value in one.verification], 0.9
        ),
        "replay.shared_p90_verification_minutes": percentile(
            [value for one in together for value in one.verification], 0.9
        ),
        "replay.settled_saving_percent": 100 * (1 - total(calm) / cost),
        "replay.settled_mean_delay_minutes": fmean(delays(calm)),
        "replay.settled_p90_delay_minutes": percentile(delays(calm), 0.9),
        "replay.full_saving_percent": 100 * (1 - total(full) / cost),
        "replay.full_p90_verification_minutes": percentile(
            [value for one in full for value in one.verification], 0.9
        ),
        "replay.stack_everything_saving_percent": 100 * (1 - total(everything) / cost),
        "replay.stack_everything_mean_delay_minutes": fmean(delays(everything)),
        "replay.stack_everything_extra_mean_delay_minutes": fmean(delays(everything))
        - fmean(delays(after)),
    }


def held_metrics(
    loads: Sequence[Load], within: float, shifts: int, seed: int
) -> Mapping[str, float]:
    one = held(loads, within, shifts, seed)
    return {
        "held.count": one.count,
        "held.by_chance": one.by_chance,
        "held.excess_percent": 100 * (one.count / one.by_chance - 1) if one.by_chance else 0.0,
        "held.shift_test_p": one.p,
        "held.median_wait_minutes": median(one.waits) if one.waits else 0.0,
        "held.same_files": one.same_files,
        "held.rebased_before_opening": one.rebased_before_opening,
        "held.changes": one.changes,
    }
