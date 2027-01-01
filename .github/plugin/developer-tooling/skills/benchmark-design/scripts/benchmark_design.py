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
"""Check that a benchmark can prove its hypotheses, and say where a measured effect is.

`check` reads a design before any run. Each contrast must change exactly one factor, predict a gain
in one stratum or more, and predict no change in one control stratum or more. Each stratum must have
enough cases to give a result. READY prints the digest that `report` requires.

`plan` gives the number of cases that one stratum needs, from the share of cases that the baseline
fails, the share of those that the change repairs, and the share of solved cases that it breaks.

`report` reads the results of a frozen design. A case counts once, whatever its number of repeats.
Three separate claims come from each target stratum:
- GAIN: more cases improve than get worse (exact sign test, two-sided).
- LOCALIZED: the stratum also improves more than the control strata (exact rank test, two-sided).
  Only cases that the baseline did not solve count here, so an easy control cannot cause this claim.
- NO_HEADROOM: the baseline solved so many cases that no gain could show.
Holm's method corrects each kind of claim over all target strata of all contrasts.

Results are tab-separated with the columns `case`, `arm`, `repeat` and one column for each metric.
Other columns are ignored.
A file that ends in `.json` is a Promptfoo report. There the case is `metadata.caseId` of the test,
the arm is the label of the prompt, and each metric is a named score. A row with a provider error
has no result, so the command stops and names it.

This command does not establish that the answer key is correct, that the arms were isolated, that
the held settings were equal, that the change reached the agent, that the cases are independent, or
that they represent other work.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction
from itertools import accumulate
from math import comb, exp, gcd, lgamma, log
from pathlib import Path
from typing import TYPE_CHECKING, Never, TypeGuard, assert_never, override

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

SCHEMA_VERSION = 1
# The cases of one target stratum and its controls together. The exact rank test of this many
# cases takes seconds; its time and memory grow with about the fourth power of the number.
MAXIMUM_CASES = 400
# `plan` leaves room for a control of the same size.
MAXIMUM_STRATUM = MAXIMUM_CASES // 2
KEYS = ("case", "arm", "repeat")
# `Fraction` alone would also read 1/2 and 1_0, and a huge exponent would stop the command.
DECIMAL = re.compile(r"-?[0-9]{1,15}(\.[0-9]{1,20})?(e-[0-9]{1,2})?")


class Outcome(StrEnum):
    READY = "READY"
    CANNOT_PROVE = "CANNOT_PROVE"
    PLANNED = "PLANNED"
    NOT_FEASIBLE = "NOT_FEASIBLE"
    REPORTED = "REPORTED"
    INVALID_DESIGN = "INVALID_DESIGN"
    INVALID_RESULTS = "INVALID_RESULTS"
    INCOMPLETE_RESULTS = "INCOMPLETE_RESULTS"
    DESIGN_CHANGED = "DESIGN_CHANGED"
    UNREADABLE_INPUT = "UNREADABLE_INPUT"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"


class Problem(StrEnum):
    """Why a readable design cannot prove what it claims."""

    NO_FACTOR_CHANGES = "NO_FACTOR_CHANGES"
    SEVERAL_FACTORS_CHANGE = "SEVERAL_FACTORS_CHANGE"
    NO_TARGET_STRATUM = "NO_TARGET_STRATUM"
    NO_CONTROL_STRATUM = "NO_CONTROL_STRATUM"
    TOO_FEW_CASES = "TOO_FEW_CASES"
    TOO_FEW_CONTROLS = "TOO_FEW_CONTROLS"
    TOO_MANY_CASES = "TOO_MANY_CASES"
    UNUSED_ARM = "UNUSED_ARM"
    SCREENED_CASE = "SCREENED_CASE"


class Better(StrEnum):
    HIGHER = "higher"
    LOWER = "lower"


class Prediction(StrEnum):
    GAIN = "GAIN"
    # A control stratum: the change must not matter here.
    NONE = "NONE"
    # Reported without a claim.
    UNKNOWN = "UNKNOWN"


class Gain(StrEnum):
    GAIN = "GAIN"
    LOSS = "LOSS"
    NO_HEADROOM = "NO_HEADROOM"
    NOT_SHOWN = "NOT_SHOWN"


class Place(StrEnum):
    LOCALIZED = "LOCALIZED"
    # The target stratum improves, but the control strata improve more.
    ELSEWHERE = "ELSEWHERE"
    # The baseline solved so many controls that the others cannot show a difference.
    CONTROL_NO_HEADROOM = "CONTROL_NO_HEADROOM"
    NOT_SHOWN = "NOT_SHOWN"


class Control(StrEnum):
    MOVED = "MOVED"
    NO_HEADROOM = "NO_HEADROOM"
    NO_CHANGE_SHOWN = "NO_CHANGE_SHOWN"


class UnusableError(Exception):
    """The input cannot support an answer; `outcome` names the reason."""

    def __init__(self, outcome: Outcome, detail: str) -> None:
        super().__init__(detail)
        self.outcome: Outcome = outcome
        self.detail: str = detail


@dataclass(frozen=True, slots=True)
class Bounded:
    """A metric with a best value, such as a share of exact answers. Its effect is a difference."""

    better: Better
    best: Fraction


@dataclass(frozen=True, slots=True)
class Open:
    """A positive metric without a best value, such as cost. Its effect is a ratio."""

    better: Better


type Metric = Bounded | Open


@dataclass(frozen=True, slots=True)
class Contrast:
    name: str
    hypothesis: str
    base: str
    changed: str
    metric: str
    predictions: Mapping[str, Prediction]

    def strata(self, prediction: Prediction) -> tuple[str, ...]:
        return tuple(name for name, value in self.predictions.items() if value is prediction)


@dataclass(frozen=True, slots=True)
class Design:
    digest: str
    alpha: Fraction
    repeats: int
    arms: Mapping[str, Mapping[str, str]]
    metrics: Mapping[str, Metric]
    strata: Mapping[str, tuple[str, ...]]
    contrasts: tuple[Contrast, ...]
    screened: frozenset[str]

    def tests(self) -> int:
        return sum(len(contrast.strata(Prediction.GAIN)) for contrast in self.contrasts)


@dataclass(frozen=True, slots=True)
class Provable:
    """A design without problems. Only `prove` creates it, and only it can be reported."""

    design: Design


@dataclass(frozen=True, slots=True)
class Unprovable:
    problems: tuple[dict[str, object], ...]


@dataclass(frozen=True, slots=True)
class Unsolved:
    """A case that the baseline left room to improve. An effect above zero is an improvement."""

    effect: Fraction


@dataclass(frozen=True, slots=True)
class Solved:
    """A case at the best value in the baseline: its effect can only be zero or a loss."""

    effect: Fraction


# --- Exact tests ---


def sign_p(wins: int, losses: int) -> Fraction:
    """Two-sided exact sign test. Ties are left out by the caller."""
    trials = wins + losses
    tail = sum(comb(trials, k) for k in range(min(wins, losses) + 1))
    return min(Fraction(1), Fraction(2 * tail, 2**trials))


def rank_p(target: Sequence[Unsolved], control: Sequence[Unsolved]) -> Fraction:
    """Two-sided exact permutation test of the rank sum, with the mean rank for equal values.

    A solved case cannot improve, so its zero effect says nothing about the change. The type
    keeps such cases out.
    """
    # The two groups give the same distance from the expected sum, so count the smaller one.
    group = min(target, control, key=len)
    size = len(group)
    if not size:
        return Fraction(1)
    ranks = whole_ranks([case.effect for case in (*target, *control)])
    places = sorted(ranks[case.effect] for case in (*target, *control))
    cases = len(places)
    middle = size * sum(places)
    distance = abs(cases * sum(ranks[case.effect] for case in group) - middle)
    if not distance:
        return Fraction(1)
    lowest, highest = (middle - distance) // cases, -((-middle - distance) // cases)
    # Count each half of the ranks alone, then join them: a full table needs 16 times the memory.
    first, second = places[: cases // 2], places[cases // 2 :]
    start = second[0]
    below = rank_sums(first, size)
    above = rank_sums([place - start for place in second], size)
    extreme = 0
    for chosen in range(max(0, size - len(first)), min(size, len(second)) + 1):
        up_to = [0, *accumulate(above[chosen])]
        last = len(up_to) - 1
        for total, ways in enumerate(below[size - chosen]):
            if ways:
                reached = total + chosen * start
                low = up_to[min(last, max(0, lowest - reached + 1))]
                high = up_to[last] - up_to[min(last, max(0, highest - reached))]
                extreme += ways * (low + high)
    return Fraction(extreme, comb(cases, size))


def whole_ranks(effects: Sequence[Fraction]) -> dict[Fraction, int]:
    """The mean rank of each value, moved and scaled to the smallest whole numbers from zero."""
    held = Counter(effects)
    doubled: dict[Fraction, int] = {}
    below = 0
    for value in sorted(held):
        doubled[value] = 2 * below + held[value] + 1
        below += held[value]
    lowest = min(doubled.values())
    step = gcd(*(rank - lowest for rank in doubled.values())) or 1
    return {value: (rank - lowest) // step for value, rank in doubled.items()}


def rank_sums(places: Sequence[int], size: int) -> list[list[int]]:
    """For each number of chosen places up to `size`, the number of choices with each sum."""
    # One whole number holds a row: slot `total` counts the choices whose places add up to total.
    slot = len(places) // 8 + 1
    rows = [1, *(0 for _ in range(min(size, len(places))))]
    for place in places:
        for chosen in range(len(rows) - 1, 0, -1):
            rows[chosen] += rows[chosen - 1] << (8 * slot * place)
    counts: list[list[int]] = []
    for row in rows:
        held = row.to_bytes(slot * (row.bit_length() // (8 * slot) + 1), "little")
        counts.append(
            [int.from_bytes(held[at : at + slot], "little") for at in range(0, len(held), slot)]
        )
    return counts


def holm(values: Sequence[Fraction]) -> tuple[Fraction, ...]:
    """Adjusted p-values, in the order of `values`."""
    adjusted = [Fraction(1)] * len(values)
    highest = Fraction(0)
    for rank, index in enumerate(sorted(range(len(values)), key=lambda i: values[i])):
        highest = max(highest, min(Fraction(1), values[index] * (len(values) - rank)))
        adjusted[index] = highest
    return tuple(adjusted)


def fewest_wins(level: Fraction) -> int:
    """The smallest number of one-way results that reaches `level`."""
    wins = 1
    while sign_p(wins, 0) > level:
        wins += 1
    return wins


def cases_for(win: float, loss: float, level: Fraction, power: float) -> tuple[int, float] | None:
    """The smallest number of cases that shows a gain with `power`, and the power it gives."""
    moved = win + loss
    shown: list[float] = []
    for trials in range(MAXIMUM_STRATUM + 1):
        needed = trials + 1
        while 2 * needed > trials + 2 and sign_p(needed - 1, trials - needed + 1) <= level:
            needed -= 1
        shown.append(sum(chance(trials, k, win / moved) for k in range(needed, trials + 1)))
        reached = sum(chance(trials, k, moved) * shown[k] for k in range(trials + 1))
        if reached >= power:
            return trials, reached
    return None


def chance(trials: int, hits: int, rate: float) -> float:
    if rate >= 1:
        return float(hits == trials)
    ways = lgamma(trials + 1) - lgamma(hits + 1) - lgamma(trials - hits + 1)
    return exp(ways + hits * log(rate) + (trials - hits) * log(1 - rate))


# --- Check a design ---


def prove(design: Design) -> Provable | Unprovable:
    found = problems(design)
    return Unprovable(tuple(found)) if found else Provable(design)


def problems(design: Design) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    level = design.alpha / max(1, design.tests())
    needed = fewest_wins(level)
    for contrast in design.contrasts:
        found += contrast_problems(design, contrast, level, needed)
    used = {arm for contrast in design.contrasts for arm in (contrast.base, contrast.changed)}
    found += [{"type": Problem.UNUSED_ARM, "arm": arm} for arm in design.arms if arm not in used]
    found += [
        {"type": Problem.SCREENED_CASE, "case": case, "stratum": stratum}
        for stratum, cases in design.strata.items()
        for case in cases
        if case in design.screened
    ]
    return found


def changed_factors(design: Design, contrast: Contrast) -> list[str]:
    base, changed = design.arms[contrast.base], design.arms[contrast.changed]
    return [factor for factor, value in base.items() if changed[factor] != value]


def contrast_problems(
    design: Design, contrast: Contrast, level: Fraction, needed: int
) -> list[dict[str, object]]:
    name = {"contrast": contrast.name}
    found: list[dict[str, object]] = []
    factors = changed_factors(design, contrast)
    if not factors:
        found.append({"type": Problem.NO_FACTOR_CHANGES, **name})
    if len(factors) > 1:
        found.append({"type": Problem.SEVERAL_FACTORS_CHANGE, **name, "factors": factors})
    targets, controls = contrast.strata(Prediction.GAIN), contrast.strata(Prediction.NONE)
    if not targets:
        found.append({"type": Problem.NO_TARGET_STRATUM, **name})
    if not controls:
        found.append({"type": Problem.NO_CONTROL_STRATUM, **name})
    control_cases = sum(len(design.strata[stratum]) for stratum in controls)
    for stratum in targets:
        cases = len(design.strata[stratum])
        if cases < needed:
            short = {"stratum": stratum, "cases": cases, "needed": needed}
            found.append({"type": Problem.TOO_FEW_CASES, **name, **short})
        elif cases + control_cases > MAXIMUM_CASES:
            held = {"stratum": stratum, "cases": cases, "control_cases": control_cases}
            found.append({"type": Problem.TOO_MANY_CASES, **name, **held, "maximum": MAXIMUM_CASES})
        elif controls and clearest_p(cases, control_cases) > level:
            short = {"stratum": stratum, "cases": cases, "control_cases": control_cases}
            found.append({"type": Problem.TOO_FEW_CONTROLS, **name, **short})
    return found


def clearest_p(target: int, control: int) -> Fraction:
    """The clearest possible result: each target case improves and no control case does."""
    return rank_p([Unsolved(Fraction(1))] * target, [Unsolved(Fraction(0))] * control)


def ready(provable: Provable) -> tuple[Outcome, dict[str, object]]:
    design = provable.design
    contrasts = [
        {
            "contrast": contrast.name,
            "changes": changed_factors(design, contrast),
            "targets": contrast.strata(Prediction.GAIN),
            "controls": contrast.strata(Prediction.NONE),
        }
        for contrast in design.contrasts
    ]
    cases = sum(len(held) for held in design.strata.values())
    sessions = cases * len(design.arms) * design.repeats
    return Outcome.READY, {"digest": design.digest, "sessions": sessions, "contrasts": contrasts}


# --- Report results ---

type Results = Mapping[tuple[str, str, str], Fraction]


@dataclass(frozen=True, slots=True)
class Part:
    """The cases of one or more strata in one contrast, divided by the result of the baseline."""

    unsolved: tuple[Unsolved, ...]
    solved: tuple[Solved, ...]

    @property
    def effects(self) -> tuple[Fraction, ...]:
        return tuple(case.effect for case in (*self.unsolved, *self.solved))

    @property
    def wins(self) -> int:
        return sum(effect > 0 for effect in self.effects)

    @property
    def losses(self) -> int:
        return sum(effect < 0 for effect in self.effects)

    @property
    def p(self) -> Fraction:
        return sign_p(self.wins, self.losses)

    def at_ceiling(self, needed: int) -> bool:
        """Whether solved cases, and not the number of cases, are why `needed` is out of reach."""
        return len(self.unsolved) < min(needed, len(self.unsolved) + len(self.solved))

    def counts(self) -> dict[str, object]:
        middle = sorted(self.effects)
        half = len(middle) // 2
        return {
            "cases": len(middle),
            "wins": self.wins,
            "losses": self.losses,
            "headroom": len(self.unsolved),
            "median_effect": rounded((middle[half] + middle[-half - 1]) / 2),
            "p": rounded(self.p),
        }


@dataclass(frozen=True, slots=True)
class Target:
    contrast: Contrast
    stratum: str
    part: Part
    controls: Part
    place_p: Fraction


def effect(metric: Metric, base: Fraction, changed: Fraction) -> Fraction:
    match metric:
        case Bounded(better):
            difference = changed - base
            return difference if better is Better.HIGHER else -difference
        case Open(better):
            # The relative saving or growth: 0.5 halves a cost, and -1 doubles it.
            relative = (changed - base) / base
            return relative if better is Better.HIGHER else -relative
        case _:
            assert_never(metric)


def classify(metric: Metric, base: Fraction, changed: Fraction) -> Unsolved | Solved:
    moved = effect(metric, base, changed)
    match metric:
        case Bounded(_, best):
            return Solved(moved) if base == best else Unsolved(moved)
        case Open():
            return Unsolved(moved)
        case _:
            assert_never(metric)


def part(design: Design, results: Results, contrast: Contrast, strata: Sequence[str]) -> Part:
    unsolved: list[Unsolved] = []
    solved: list[Solved] = []
    for case in (case for stratum in strata for case in design.strata[stratum]):
        base = results[case, contrast.base, contrast.metric]
        changed = results[case, contrast.changed, contrast.metric]
        match classify(design.metrics[contrast.metric], base, changed):
            case Unsolved() as held:
                unsolved.append(held)
            case Solved() as held:
                solved.append(held)
            case never:
                assert_never(never)
    return Part(tuple(unsolved), tuple(solved))


def gain(target: Part, adjusted: Fraction, alpha: Fraction) -> Gain:
    if adjusted <= alpha:
        return Gain.GAIN if target.wins > target.losses else Gain.LOSS
    if target.at_ceiling(fewest_wins(alpha)):
        return Gain.NO_HEADROOM
    return Gain.NOT_SHOWN


def place(target: Target, adjusted: Fraction, alpha: Fraction) -> Place:
    mine, controls = target.part.unsolved, target.controls.unsolved
    every_control = len(controls) + len(target.controls.solved)
    # The solved controls are the reason only when the same test could show a result with them.
    if clearest_p(len(mine), len(controls)) > alpha >= clearest_p(len(mine), every_control):
        return Place.CONTROL_NO_HEADROOM
    if adjusted > alpha or target.part.wins <= target.part.losses:
        return Place.NOT_SHOWN
    pairs = [(case.effect, other.effect) for case in mine for other in controls]
    more = sum((one > other) - (one < other) for one, other in pairs)
    return Place.LOCALIZED if more > 0 else Place.ELSEWHERE


def control(controls: Part, alpha: Fraction) -> Control:
    # No correction: a control that moves is a warning, so it must be easy to raise.
    if controls.p <= alpha:
        return Control.MOVED
    if controls.at_ceiling(fewest_wins(alpha)):
        return Control.NO_HEADROOM
    return Control.NO_CHANGE_SHOWN


def report(provable: Provable, results: Results) -> tuple[Outcome, dict[str, object]]:
    design = provable.design
    pooled = {
        contrast.name: part(design, results, contrast, contrast.strata(Prediction.NONE))
        for contrast in design.contrasts
    }
    targets: list[Target] = []
    for contrast in design.contrasts:
        for stratum in contrast.strata(Prediction.GAIN):
            mine, controls = part(design, results, contrast, [stratum]), pooled[contrast.name]
            # A localized gain needs both facts, so the weaker one decides.
            place_p = max(mine.p, rank_p(mine.unsolved, controls.unsolved))
            targets.append(Target(contrast, stratum, mine, controls, place_p))
    gains = holm([target.part.p for target in targets])
    places = holm([target.place_p for target in targets])
    rows = [
        {
            "contrast": target.contrast.name,
            "stratum": target.stratum,
            "gain": gain(target.part, gain_p, design.alpha),
            "place": place(target, place_p, design.alpha),
            "gain_p": rounded(gain_p),
            "place_p": rounded(place_p),
            **target.part.counts(),
        }
        for target, gain_p, place_p in zip(targets, gains, places, strict=True)
    ]
    controls = [
        {
            "contrast": contrast.name,
            "strata": contrast.strata(Prediction.NONE),
            "control": control(pooled[contrast.name], design.alpha),
            **pooled[contrast.name].counts(),
        }
        for contrast in design.contrasts
    ]
    explored = [
        {
            "contrast": contrast.name,
            "stratum": stratum,
            **part(design, results, contrast, [stratum]).counts(),
        }
        for contrast in design.contrasts
        for stratum in contrast.strata(Prediction.UNKNOWN)
    ]
    return Outcome.REPORTED, {"targets": rows, "controls": controls, "explored": explored}


def rounded(value: Fraction) -> float:
    return float(f"{float(value):.4g}")


# --- Read the inputs ---


def invalid(detail: str) -> UnusableError:
    return UnusableError(Outcome.INVALID_DESIGN, detail)


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def is_list(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def object_at(value: object, where: str) -> dict[str, object]:
    if not is_object(value) or not value:
        message = f"{where} must be an object with one entry or more"
        raise invalid(message)
    return value


def fields(value: object, where: str, names: Sequence[str]) -> dict[str, object]:
    found = object_at(value, where)
    if set(found) != set(names):
        message = f"{where} must have exactly these fields: {', '.join(names)}"
        raise invalid(message)
    return found


def text(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        message = f"{where} must be text that is not blank"
        raise invalid(message)
    return value


def texts(value: object, where: str) -> tuple[str, ...]:
    if not is_list(value):
        message = f"{where} must be a list"
        raise invalid(message)
    found = tuple(text(item, where) for item in value)
    if len(set(found)) != len(found):
        message = f"{where} has an entry twice"
        raise invalid(message)
    return found


def known(value: object, where: str, names: Mapping[str, object]) -> str:
    name = text(value, where)
    if name not in names:
        message = f"{where} names {name!r}, which the design does not declare"
        raise invalid(message)
    return name


def number(value: object, where: str) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, int | float):
        message = f"{where} must be a number"
        raise invalid(message)
    return decimal(str(value), where, Outcome.INVALID_DESIGN)


def decimal(value: str, where: str, outcome: Outcome) -> Fraction:
    if DECIMAL.fullmatch(value) is None:
        raise UnusableError(outcome, f"{where} must be a decimal number")
    return Fraction(value)


def choice[T: StrEnum](value: object, where: str, kind: type[T]) -> T:
    name = text(value, where)
    if name not in {item.value for item in kind}:
        message = f"{where} must be one of {', '.join(item.value for item in kind)}"
        raise invalid(message)
    return kind(name)


def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    found = dict(pairs)
    if len(found) != len(pairs):
        message = "an object has the same name twice"
        raise invalid(message)
    return found


def constant(name: str) -> Never:
    message = f"{name} is not a number"
    raise invalid(message)


class Written(str):
    """A JSON number as it was written, apart from a JSON string."""

    __slots__: tuple[str, ...] = ()


# `ResultFailureReason.ERROR` in Promptfoo: the provider gave no answer to grade.
PROMPTFOO_ERROR = "2"


def inside(value: object, name: str) -> object:
    """The member of a JSON object, or None when there is no such object or member."""
    return value.get(name) if is_object(value) else None


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise UnusableError(Outcome.UNREADABLE_INPUT, f"{path}: {error}") from None


def read_design(path: Path) -> Design:
    try:
        document: object = json.loads(
            read_text(path), object_pairs_hook=unique, parse_constant=constant
        )
    except (json.JSONDecodeError, RecursionError) as error:
        message = f"not JSON: {error}"
        raise invalid(message) from None
    names = ("schema_version", "alpha", "repeats", "held", "factors", "arms", "metrics", "strata")
    root = fields(document, "the design", (*names, "contrasts", "screened"))
    if root["schema_version"] != SCHEMA_VERSION:
        message = f"schema_version must be {SCHEMA_VERSION}"
        raise invalid(message)
    alpha = number(root["alpha"], "alpha")
    if not 0 < alpha < 1:
        message = "alpha must be between 0 and 1"
        raise invalid(message)
    repeats = root["repeats"]
    if isinstance(repeats, bool) or not isinstance(repeats, int) or repeats < 1:
        message = "repeats must be a whole number above 0"
        raise invalid(message)
    for name, value in object_at(root["held"], "held").items():
        _ = text(value, f"held.{name}")
    metrics = {
        name: read_metric(value, f"metrics.{name}")
        for name, value in object_at(root["metrics"], "metrics").items()
    }
    if reserved := metrics.keys() & set(KEYS):
        message = f"metrics cannot use the name {min(reserved)!r}"
        raise invalid(message)
    arms = read_arms(root)
    strata = read_strata(root["strata"])
    return Design(
        digest=hashlib.sha256(
            json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        alpha=alpha,
        repeats=repeats,
        arms=arms,
        metrics=metrics,
        strata=strata,
        contrasts=read_contrasts(root["contrasts"], arms, metrics, strata),
        screened=frozenset(texts(root["screened"], "screened")),
    )


def read_metric(value: object, where: str) -> Metric:
    kind = object_at(value, where).get("type")
    if kind == "open":
        held = fields(value, where, ("type", "better"))
        return Open(choice(held["better"], f"{where}.better", Better))
    if kind == "bounded":
        held = fields(value, where, ("type", "better", "best"))
        better = choice(held["better"], f"{where}.better", Better)
        return Bounded(better, number(held["best"], f"{where}.best"))
    message = f"{where}.type must be bounded or open"
    raise invalid(message)


def read_arms(root: Mapping[str, object]) -> dict[str, dict[str, str]]:
    factors = {
        name: texts(value, f"factors.{name}")
        for name, value in object_at(root["factors"], "factors").items()
    }
    arms: dict[str, dict[str, str]] = {}
    for arm, value in object_at(root["arms"], "arms").items():
        levels = fields(value, f"arms.{arm}", tuple(factors))
        arms[arm] = {
            factor: known(levels[factor], f"arms.{arm}.{factor}", dict.fromkeys(allowed))
            for factor, allowed in factors.items()
        }
    return arms


def read_strata(value: object) -> dict[str, tuple[str, ...]]:
    strata: dict[str, tuple[str, ...]] = {}
    seen: set[str] = set()
    for name, item in object_at(value, "strata").items():
        held = fields(item, f"strata.{name}", ("mechanism", "cases"))
        _ = text(held["mechanism"], f"strata.{name}.mechanism")
        cases = texts(held["cases"], f"strata.{name}.cases")
        if not cases:
            message = f"strata.{name} has no case"
            raise invalid(message)
        if again := seen & set(cases):
            message = f"case {min(again)!r} is in two strata"
            raise invalid(message)
        seen |= set(cases)
        strata[name] = cases
    return strata


def read_contrasts(
    value: object,
    arms: Mapping[str, object],
    metrics: Mapping[str, object],
    strata: Mapping[str, object],
) -> tuple[Contrast, ...]:
    contrasts: list[Contrast] = []
    for name, item in object_at(value, "contrasts").items():
        where = f"contrasts.{name}"
        held = fields(item, where, ("hypothesis", "from", "to", "metric", "predictions"))
        predictions = fields(held["predictions"], f"{where}.predictions", tuple(strata))
        contrasts.append(
            Contrast(
                name=name,
                hypothesis=text(held["hypothesis"], f"{where}.hypothesis"),
                base=known(held["from"], f"{where}.from", arms),
                changed=known(held["to"], f"{where}.to", arms),
                metric=known(held["metric"], f"{where}.metric", metrics),
                predictions={
                    stratum: choice(predictions[stratum], f"{where}.{stratum}", Prediction)
                    for stratum in strata
                },
            )
        )
    return tuple(contrasts)


type Run = tuple[str, str, str]


def bad_row(detail: str) -> UnusableError:
    return UnusableError(Outcome.INVALID_RESULTS, detail)


def read_rows(path: Path, columns: Sequence[str]) -> list[tuple[int, dict[str, str]]]:
    """Each row with its line number. The header holds each of `columns`, and no name twice."""
    header, *lines = csv.reader(read_text(path).splitlines() or [""], delimiter="\t")
    if len(set(header)) != len(header) or not set(columns) <= set(header):
        message = f"the header must have these columns once: {', '.join(columns)}"
        raise bad_row(message)
    rows: list[tuple[int, dict[str, str]]] = []
    for line, cells in enumerate(lines, start=2):
        if len(cells) != len(header):
            message = f"line {line} does not have one cell for each column"
            raise bad_row(message)
        rows.append((line, dict(zip(header, cells, strict=True))))
    return rows


def promptfoo_rows(path: Path, metrics: Sequence[str]) -> list[tuple[int, dict[str, str]]]:
    """The rows of a Promptfoo report, numbered from 1. Numbers keep their written digits."""
    try:
        document: object = json.loads(
            read_text(path), parse_float=Written, parse_int=Written, parse_constant=Written
        )
    except (json.JSONDecodeError, RecursionError) as error:
        message = f"not JSON: {error}"
        raise bad_row(message) from None
    found = inside(inside(document, "results"), "results")
    if not is_list(found):
        message = "a Promptfoo report holds its rows in results.results"
        raise bad_row(message)
    rows: list[tuple[int, dict[str, str]]] = []
    for line, item in enumerate(found, start=1):
        case = inside(inside(inside(item, "testCase"), "metadata"), "caseId")
        arm = inside(inside(item, "prompt"), "label")
        # Promptfoo writes the index only for a run with more than one repeat.
        repeat = item.get("repeatIndex", Written("0")) if is_object(item) else None
        if not isinstance(case, str) or not isinstance(arm, str) or not isinstance(repeat, Written):
            message = f"row {line} needs testCase.metadata.caseId, prompt.label and repeatIndex"
            raise bad_row(message)
        if inside(item, "failureReason") == PROMPTFOO_ERROR:
            message = f"row {line}: {case}, {arm} ended with a provider error"
            raise bad_row(message)
        scores = inside(item, "namedScores")
        row = {"case": case, "arm": arm, "repeat": str(int(repeat) + 1)}
        for name in metrics:
            score = inside(scores, name)
            if not isinstance(score, Written):
                message = f"row {line}: {case}, {arm} has no numeric named score {name!r}"
                raise bad_row(message)
            row[name] = str(score)
        rows.append((line, row))
    return rows


def read_results(path: Path, design: Design) -> Results:
    """The mean of the repeats for each case, arm and metric. Every planned run must be present."""
    planned = [
        (case, arm, str(index))
        for cases in design.strata.values()
        for case in cases
        for arm in design.arms
        for index in range(1, design.repeats + 1)
    ]
    expected = set(planned)
    runs: dict[Run, dict[str, Fraction]] = {}
    rows = (
        promptfoo_rows(path, tuple(design.metrics))
        if path.suffix == ".json"
        else read_rows(path, (*KEYS, *design.metrics))
    )
    for line, row in rows:
        run = row["case"], row["arm"], row["repeat"]
        if run not in expected:
            message = f"line {line}: the design does not plan the run {', '.join(run)}"
            raise bad_row(message)
        if run in runs:
            message = f"line {line}: the run {', '.join(run)} is there twice"
            raise bad_row(message)
        runs[run] = {
            name: read_value(row[name], metric, f"line {line}: {name}")
            for name, metric in design.metrics.items()
        }
    absent = [run for run in planned if run not in runs]
    if absent:
        first = ", ".join(absent[0])
        raise UnusableError(
            Outcome.INCOMPLETE_RESULTS,
            f"{len(absent)} of {len(planned)} planned runs are absent; the first is {first}",
        )
    means: dict[tuple[str, str, str], Fraction] = {}
    for (case, arm, _), values in runs.items():
        for name, value in values.items():
            held = means.get((case, arm, name), Fraction(0))
            means[case, arm, name] = held + value / design.repeats
    return means


def read_value(cell: str, metric: Metric, where: str) -> Fraction:
    value = decimal(cell, where, Outcome.INVALID_RESULTS)
    match metric:
        case Open():
            if value <= 0:
                raise UnusableError(Outcome.INVALID_RESULTS, f"{where} must be above 0")
        case Bounded(better, best):
            if value > best if better is Better.HIGHER else value < best:
                raise UnusableError(Outcome.INVALID_RESULTS, f"{where} is past the best value")
        case _:
            assert_never(metric)
    return value


# --- Commands ---


@dataclass(frozen=True, slots=True)
class Check:
    design: Path


@dataclass(frozen=True, slots=True)
class Plan:
    win: float
    loss: float
    level: Fraction
    power: float


@dataclass(frozen=True, slots=True)
class Report:
    design: Path
    results: Path
    frozen: str


type Command = Check | Plan | Report


class Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> Never:
        raise UnusableError(Outcome.INVALID_ARGUMENTS, message)


@dataclass(slots=True)
class Values(argparse.Namespace):
    command: str = ""
    design: Path = Path()
    results: Path = Path()
    frozen: str = ""
    baseline_fails: str = ""
    repaired: str = ""
    broken: str = ""
    tests: int = 1
    alpha: str = ""
    power: str = ""


def share(value: str, name: str) -> Fraction:
    top, _, bottom = value.partition("/")
    parts = decimal(top, name, Outcome.INVALID_ARGUMENTS)
    whole = decimal(bottom or "1", name, Outcome.INVALID_ARGUMENTS)
    if whole <= 0:
        raise UnusableError(Outcome.INVALID_ARGUMENTS, f"{name} must be a share such as 0.6 or 3/5")
    found = parts / whole
    if not 0 <= found <= 1:
        raise UnusableError(Outcome.INVALID_ARGUMENTS, f"{name} must be from 0 to 1")
    return found


def parse_arguments(argv: Sequence[str] | None) -> Command:
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    checker = commands.add_parser("check", help="check a design before any run")
    planner = commands.add_parser("plan", help="give the number of cases for one stratum")
    reporter = commands.add_parser("report", help="report the results of a frozen design")
    for command in (checker, reporter):
        _ = command.add_argument("design", type=Path, help="the design, as JSON")
    _ = reporter.add_argument(
        "results", type=Path, help="a Promptfoo .json report, or tab-separated rows"
    )
    _ = reporter.add_argument("--frozen", required=True, help="the digest that `check` printed")
    for name, meaning in (
        ("--baseline-fails", "share of cases that the baseline fails, from the screen"),
        ("--repaired", "share of those cases that the change must repair to matter"),
        ("--broken", "share of solved cases that the change can break"),
    ):
        _ = planner.add_argument(name, required=True, help=meaning)
    _ = planner.add_argument(
        "--tests", type=int, required=True, help="target strata, all contrasts"
    )
    _ = planner.add_argument("--alpha", default="0.05")
    _ = planner.add_argument("--power", default="0.8")
    values = parser.parse_args(argv, Values())
    if values.command == "check":
        return Check(values.design)
    if values.command == "report":
        return Report(values.design, values.results, values.frozen)
    alpha, power = share(values.alpha, "--alpha"), share(values.power, "--power")
    if values.tests < 1 or not 0 < alpha < 1 or not 0 < power < 1:
        message = "--tests must be above 0, and --alpha and --power must be between 0 and 1"
        raise UnusableError(Outcome.INVALID_ARGUMENTS, message)
    fails = share(values.baseline_fails, "--baseline-fails")
    return Plan(
        win=float(fails * share(values.repaired, "--repaired")),
        loss=float((1 - fails) * share(values.broken, "--broken")),
        level=alpha / values.tests,
        power=float(power),
    )


def plan(command: Plan) -> tuple[Outcome, dict[str, object]]:
    rates = {"wins": round(command.win, 4), "losses": round(command.loss, 4)}
    if command.win <= command.loss:
        return Outcome.NOT_FEASIBLE, {
            **rates,
            "detail": "the change would not win more than it loses",
        }
    needed = cases_for(command.win, command.loss, command.level, command.power)
    if needed is None:
        return Outcome.NOT_FEASIBLE, {**rates, "detail": f"needs more than {MAXIMUM_STRATUM} cases"}
    cases, reached = needed
    return Outcome.PLANNED, {**rates, "cases": cases, "power": round(reached, 3)}


def run(command: Command) -> tuple[Outcome, dict[str, object]]:
    match command:
        case Check(path):
            match prove(read_design(path)):
                case Provable() as provable:
                    return ready(provable)
                case Unprovable(problems=found):
                    return Outcome.CANNOT_PROVE, {"problems": found}
                case never:
                    assert_never(never)
        case Plan():
            return plan(command)
        case Report(path, results, frozen):
            design = read_design(path)
            if design.digest != frozen:
                message = f"the design has the digest {design.digest}"
                raise UnusableError(Outcome.DESIGN_CHANGED, message)
            match prove(design):
                case Provable() as provable:
                    return report(provable, read_results(results, design))
                case Unprovable(problems=found):
                    return Outcome.CANNOT_PROVE, {"problems": found}
                case never:
                    assert_never(never)
        case _:
            assert_never(command)


def exit_code(outcome: Outcome) -> int:
    match outcome:
        case Outcome.READY | Outcome.PLANNED | Outcome.REPORTED:
            return 0
        case Outcome.CANNOT_PROVE | Outcome.NOT_FEASIBLE:
            return 1
        case (
            Outcome.INVALID_DESIGN
            | Outcome.INVALID_RESULTS
            | Outcome.INCOMPLETE_RESULTS
            | Outcome.DESIGN_CHANGED
            | Outcome.UNREADABLE_INPUT
            | Outcome.INVALID_ARGUMENTS
        ):
            return 2
        case _:
            assert_never(outcome)


def main(argv: Sequence[str] | None = None) -> int:
    try:
        outcome, evidence = run(parse_arguments(argv))
    except UnusableError as error:
        outcome, evidence = error.outcome, {"detail": error.detail}
    print(json.dumps({"schema_version": SCHEMA_VERSION, "type": outcome, **evidence}))
    return exit_code(outcome)


if __name__ == "__main__":
    raise SystemExit(main())
