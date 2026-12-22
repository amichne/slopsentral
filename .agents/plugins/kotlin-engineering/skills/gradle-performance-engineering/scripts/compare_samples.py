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
"""Turn the raw samples of a baseline and a candidate into one performance verdict.

The method has no random part. Each median gets the exact distribution-free confidence
interval that binomial order statistics supply, at 95% confidence or more. An independent
design compares the two intervals. A paired design uses the interval of the per-pair deltas
(candidate - baseline). A verdict needs separated uncertainty and a median effect that
reaches the declared minimum.

Cancellation usually removes slow runs, so the runs that survive look better. A cohort that
looks better but has a higher cancellation rate (cancelled / all attempts) proves nothing.

This command does not establish that the declared identities are true, that the runs were
independent or in a fair order, that runners, toolchains, and caches matched, that the minimum
effect was chosen before measurement, that the outputs are correct, or that tail latency and
cost are acceptable. It does not correct the bias when both cohorts lose runs at the same rate,
or when a baseline that fails more often looks better. In an independent design, the stated confidence applies to each interval,
not to both together.
"""

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from fractions import Fraction
from math import comb
from pathlib import Path
from typing import TypeGuard, assert_never

SCHEMA_VERSION = 1
MINIMUM_CONFIDENCE = Fraction(95, 100)
# The smallest count whose min..max interval reaches 95%: 1 - 2 / 2**6 = 96.875%.
MINIMUM_SAMPLES = 6
# Numbers outside 1e-100..1e101 are not measurements, and they make exact arithmetic costly.
MAXIMUM_EXPONENT = 100
# gradle-profiler writes no unit in the CSV. Its source declares these samples in milliseconds.
PROFILER_UNIT = "ms"
PROFILER_SAMPLES = frozenset({"total execution time", "task start", "garbage collection time"})
PROFILER_HEADER = ("scenario", "version", "tasks", "value")
PROFILER_BUILD = re.compile(r"(?P<phase>warm-up|measured) build #(?P<iteration>[1-9][0-9]*)")

type Json = str | int | float | bool | None | Sequence[Json] | Mapping[str, Json]


class Outcome(StrEnum):
    IMPROVEMENT_DEMONSTRATED = "IMPROVEMENT_DEMONSTRATED"
    REGRESSION_DEMONSTRATED = "REGRESSION_DEMONSTRATED"
    INCONCLUSIVE = "INCONCLUSIVE"
    EVIDENCE_UNAVAILABLE = "EVIDENCE_UNAVAILABLE"


class Doubt(StrEnum):
    """Why comparable evidence supports no conclusion."""

    TOO_FEW_SAMPLES = "TOO_FEW_SAMPLES"
    UNCERTAINTY_OVERLAPS = "UNCERTAINTY_OVERLAPS"
    BELOW_MINIMUM_EFFECT = "BELOW_MINIMUM_EFFECT"
    CANDIDATE_FAILS_MORE_OFTEN = "CANDIDATE_FAILS_MORE_OFTEN"
    CANDIDATE_CANCELLED_MORE_OFTEN = "CANDIDATE_CANCELLED_MORE_OFTEN"
    BASELINE_CANCELLED_MORE_OFTEN = "BASELINE_CANCELLED_MORE_OFTEN"


class Gap(StrEnum):
    """Why the evidence cannot be compared."""

    INPUT_UNREADABLE = "INPUT_UNREADABLE"
    MALFORMED_INPUT = "MALFORMED_INPUT"
    COHORTS_NOT_COMPARABLE = "COHORTS_NOT_COMPARABLE"
    MIXED_UNITS = "MIXED_UNITS"
    EMPTY_COHORT = "EMPTY_COHORT"
    NO_SUCCESSFUL_SAMPLE = "NO_SUCCESSFUL_SAMPLE"
    UNEQUAL_PAIRS = "UNEQUAL_PAIRS"
    INVALID_NUMBER = "INVALID_NUMBER"
    NEGATIVE_VALUE = "NEGATIVE_VALUE"
    ZERO_BASELINE = "ZERO_BASELINE"
    INCOMPLETE_BENCHMARK = "INCOMPLETE_BENCHMARK"


class Direction(StrEnum):
    LOWER = "lower"
    HIGHER = "higher"


class Design(StrEnum):
    PAIRED = "paired"
    INDEPENDENT = "independent"


class EffectKind(StrEnum):
    ABSOLUTE = "absolute"
    PERCENT = "percent"


class Intervention(StrEnum):
    """The one identity field that the experiment changes on purpose."""

    REVISION = "revision"
    INVOCATION = "invocation"


class RunOutcome(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Position(StrEnum):
    """Where the candidate's uncertainty lies relative to the baseline."""

    BELOW = "below"
    ABOVE = "above"
    OVERLAPS = "overlaps"


class EvidenceError(ValueError):
    def __init__(self, gap: Gap, detail: str) -> None:
        super().__init__(detail)
        self.gap: Gap = gap
        self.detail: str = detail


@dataclass(frozen=True, slots=True)
class JsonObject:
    members: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class Identity:
    revision: str
    scenario: str
    invocation: str


@dataclass(frozen=True, slots=True)
class Success:
    label: str
    value: Fraction


@dataclass(frozen=True, slots=True)
class Failed:
    label: str


@dataclass(frozen=True, slots=True)
class Cancelled:
    label: str


type Run = Success | Failed | Cancelled


@dataclass(frozen=True, slots=True)
class RawSource:
    """The input file holds the samples."""


@dataclass(frozen=True, slots=True)
class ProfilerSource:
    scenario: str
    tool: str
    tasks: str
    sample: str


type Source = RawSource | ProfilerSource


@dataclass(frozen=True, slots=True)
class Cohort:
    identity: Identity
    source: Source
    runs: tuple[Run, ...]


@dataclass(frozen=True, slots=True)
class MinimumEffect:
    kind: EffectKind
    value: Fraction


@dataclass(frozen=True, slots=True)
class Experiment:
    metric: str
    unit: str
    direction: Direction
    minimum: MinimumEffect
    design: Design
    intervention: Intervention
    baseline: Cohort
    candidate: Cohort


@dataclass(frozen=True, slots=True)
class Interval:
    lower: Fraction
    upper: Fraction
    confidence: Fraction


@dataclass(frozen=True, slots=True)
class TooFew:
    count: int


@dataclass(frozen=True, slots=True)
class Summary:
    count: int
    median: Fraction
    mad: Fraction
    interval: Interval | TooFew


@dataclass(frozen=True, slots=True)
class IndependentComparison:
    baseline: Summary
    candidate: Summary

    @property
    def delta(self) -> Fraction:
        return self.candidate.median - self.baseline.median


@dataclass(frozen=True, slots=True)
class PairedComparison:
    baseline: Summary
    candidate: Summary
    deltas: Summary

    @property
    def delta(self) -> Fraction:
        return self.deltas.median


type Comparison = IndependentComparison | PairedComparison


@dataclass(frozen=True, slots=True)
class Improvement:
    pass


@dataclass(frozen=True, slots=True)
class Regression:
    pass


@dataclass(frozen=True, slots=True)
class Inconclusive:
    reason: Doubt


@dataclass(frozen=True, slots=True)
class Unavailable:
    reason: Gap
    detail: str


type Verdict = Improvement | Regression | Inconclusive | Unavailable


@dataclass(frozen=True, slots=True)
class Report:
    verdict: Verdict
    evidence: Mapping[str, Json]


# Parse the input once.


def malformed(detail: str) -> EvidenceError:
    return EvidenceError(Gap.MALFORMED_INPUT, detail)


def json_number(text: str) -> Decimal:
    try:
        return Decimal(text)
    except InvalidOperation:
        return Decimal("NaN")


def json_object(pairs: list[tuple[str, object]]) -> JsonObject:
    repeated = [key for key, count in Counter(key for key, _ in pairs).items() if count > 1]
    if repeated:
        detail = f"repeated key: {repeated[0]}"
        raise malformed(detail)
    return JsonObject(dict(pairs))


def is_array(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def members(
    value: object, where: str, required: frozenset[str], optional: frozenset[str] = frozenset()
) -> Mapping[str, object]:
    if not isinstance(value, JsonObject):
        detail = f"{where}: expected an object"
        raise malformed(detail)
    keys = value.members.keys()
    if missing := sorted(required - keys):
        detail = f"{where}: missing {', '.join(missing)}"
        raise malformed(detail)
    if unknown := sorted(keys - required - optional):
        detail = f"{where}: unknown {', '.join(unknown)}"
        raise malformed(detail)
    return value.members


def text(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        detail = f"{where}: expected text"
        raise malformed(detail)
    return value


def choice[Choice: StrEnum](kind: type[Choice], value: object, where: str) -> Choice:
    for member in kind:
        if member.value == value:
            return member
    detail = f"{where}: expected one of {', '.join(kind)}"
    raise malformed(detail)


def number(value: object, where: str) -> Fraction:
    if (
        not isinstance(value, Decimal)
        or not value.is_finite()
        or (value and abs(value.adjusted()) > MAXIMUM_EXPONENT)
    ):
        raise EvidenceError(Gap.INVALID_NUMBER, f"{where}: expected a finite number")
    # A zero can also carry a huge exponent, so do not expand it.
    return Fraction(value) if value else Fraction(0)


def measurement(value: object, where: str) -> Fraction:
    parsed = number(value, where)
    if parsed < 0:
        raise EvidenceError(Gap.NEGATIVE_VALUE, f"{where}: a measurement cannot be negative")
    return parsed


def parse_minimum(value: object) -> MinimumEffect:
    fields = members(value, "minimum_effect", frozenset({"kind", "value"}))
    minimum = MinimumEffect(
        choice(EffectKind, fields["kind"], "minimum_effect.kind"),
        number(fields["value"], "minimum_effect.value"),
    )
    if minimum.value <= 0:
        detail = "minimum_effect.value: expected a positive number"
        raise malformed(detail)
    return minimum


def parse_identity(value: object, where: str) -> Identity:
    fields = members(value, where, frozenset({"revision", "scenario", "invocation"}))
    return Identity(
        text(fields["revision"], f"{where}.revision"),
        text(fields["scenario"], f"{where}.scenario"),
        text(fields["invocation"], f"{where}.invocation"),
    )


def parse_run(value: object, where: str, design: Design, ordinal: int) -> Run:
    match design:
        case Design.PAIRED:
            fields = members(value, where, frozenset({"outcome", "pair"}), frozenset({"value"}))
            label = text(fields["pair"], f"{where}.pair")
        case Design.INDEPENDENT:
            fields = members(value, where, frozenset({"outcome"}), frozenset({"value"}))
            label = str(ordinal)
        case _:
            assert_never(design)
    values = [measurement(fields[key], f"{where}.{key}") for key in ("value",) if key in fields]
    outcome = choice(RunOutcome, fields["outcome"], f"{where}.outcome")
    match outcome:
        case RunOutcome.SUCCESS:
            if not values:
                detail = f"{where}: a successful sample needs a value"
                raise malformed(detail)
            return Success(label, values[0])
        case RunOutcome.FAILED:
            return Failed(label)
        case RunOutcome.CANCELLED:
            return Cancelled(label)
        case _:
            assert_never(outcome)


def parse_runs(value: object, where: str, design: Design) -> tuple[Run, ...]:
    if not is_array(value):
        detail = f"{where}: expected an array"
        raise malformed(detail)
    return tuple(
        parse_run(item, f"{where}[{index}]", design, index + 1) for index, item in enumerate(value)
    )


def read_text(path: Path, name: str) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        detail = f"{name}: {error.strerror or type(error).__name__}"
        raise EvidenceError(Gap.INPUT_UNREADABLE, detail) from error
    except ValueError as error:
        detail = f"{name}: expected a valid path to UTF-8 text"
        raise malformed(detail) from error


# Read the wide benchmark.csv that gradle-profiler writes by default.


def profiler_rows(content: str, name: str) -> list[list[str]]:
    rows = [line.split(",") for line in content.splitlines()]
    if tuple(row[0] for row in rows[: len(PROFILER_HEADER)]) != PROFILER_HEADER:
        detail = f"{name}: expected the wide gradle-profiler CSV format"
        raise malformed(detail)
    # The profiler does not quote a comma in a scenario title, so such a title shifts columns.
    if len({len(row) for row in rows}) != 1:
        detail = f"{name}: rows differ in width; remove commas from the scenario titles"
        raise malformed(detail)
    return rows


def parse_profiler(value: object, where: str, base: Path) -> tuple[ProfilerSource, tuple[Run, ...]]:
    fields = members(
        value,
        where,
        frozenset({"path", "scenario", "sample", "iterations"}),
        frozenset({"tool"}),
    )
    name = text(fields["path"], f"{where}.path")
    scenario = text(fields["scenario"], f"{where}.scenario")
    sample = text(fields["sample"], f"{where}.sample")
    if sample not in PROFILER_SAMPLES:
        detail = f"{where}.sample: expected one of {', '.join(sorted(PROFILER_SAMPLES))}"
        raise malformed(detail)
    tool = text(fields["tool"], f"{where}.tool") if "tool" in fields else ""
    iterations = number(fields["iterations"], f"{where}.iterations")
    rows = profiler_rows(read_text(base / name, name), name)
    titles, tools, tasks, samples = rows[: len(PROFILER_HEADER)]
    columns = [
        index
        for index in range(1, len(titles))
        if titles[index] == scenario and samples[index] == sample and tool in ("", tools[index])
    ]
    if len(columns) != 1:
        detail = f"{where}: {len(columns)} columns match the scenario, sample, and tool"
        raise malformed(detail)
    column = columns[0]
    runs: list[Run] = []
    for row in rows[len(PROFILER_HEADER) :]:
        build = PROFILER_BUILD.fullmatch(row[0])
        if build is None:
            detail = f"{name}: unknown row {row[0]!r}"
            raise malformed(detail)
        if build["phase"] == "measured" and row[column]:
            cell = f"{name}: {row[0]}"
            runs.append(Success(build["iteration"], measurement(json_number(row[column]), cell)))
    # A failed build stops its scenario and leaves no row, so a short column hides a failure.
    if [run.label for run in runs] != [str(index + 1) for index in range(len(runs))] or (
        len(runs) != iterations
    ):
        detail = f"{where}: the CSV has {len(runs)} of {float(iterations):g} configured iterations"
        raise EvidenceError(Gap.INCOMPLETE_BENCHMARK, detail)
    return ProfilerSource(scenario, tools[column], tasks[column], sample), tuple(runs)


def parse_cohort(value: object, where: str, unit: str, design: Design, base: Path) -> Cohort:
    fields = members(
        value,
        where,
        frozenset({"identity", "unit"}),
        frozenset({"samples", "gradle_profiler_csv"}),
    )
    identity = parse_identity(fields["identity"], f"{where}.identity")
    if ("samples" in fields) == ("gradle_profiler_csv" in fields):
        detail = f"{where}: expected either samples or gradle_profiler_csv"
        raise malformed(detail)
    cohort_unit = text(fields["unit"], f"{where}.unit")
    if cohort_unit != unit:
        detail = f"{where}.unit is {cohort_unit}, but the metric unit is {unit}"
        raise EvidenceError(Gap.MIXED_UNITS, detail)
    if "samples" in fields:
        runs = parse_runs(fields["samples"], f"{where}.samples", design)
        return Cohort(identity, RawSource(), runs)
    if cohort_unit != PROFILER_UNIT:
        detail = f"{where}.unit is {cohort_unit}, but gradle-profiler reports {PROFILER_UNIT}"
        raise EvidenceError(Gap.MIXED_UNITS, detail)
    if design is Design.PAIRED:
        detail = f"{where}: a gradle-profiler CSV has no pair identity; use independent"
        raise malformed(detail)
    source, runs = parse_profiler(
        fields["gradle_profiler_csv"], f"{where}.gradle_profiler_csv", base
    )
    return Cohort(identity, source, runs)


def parse_experiment(content: str, base: Path) -> Experiment:
    try:
        document: object = json.loads(
            content,
            object_pairs_hook=json_object,
            parse_float=json_number,
            parse_int=json_number,
            parse_constant=json_number,
        )
    except (json.JSONDecodeError, RecursionError) as error:
        detail = f"the input is not JSON: {error}"
        raise malformed(detail) from error
    fields = members(
        document,
        "input",
        frozenset(
            {
                "schema_version",
                "metric",
                "unit",
                "direction",
                "minimum_effect",
                "design",
                "intervention",
                "baseline",
                "candidate",
            }
        ),
    )
    if fields["schema_version"] != Decimal(SCHEMA_VERSION):
        detail = f"schema_version: expected {SCHEMA_VERSION}"
        raise malformed(detail)
    unit = text(fields["unit"], "unit")
    design = choice(Design, fields["design"], "design")
    return Experiment(
        metric=text(fields["metric"], "metric"),
        unit=unit,
        direction=choice(Direction, fields["direction"], "direction"),
        minimum=parse_minimum(fields["minimum_effect"]),
        design=design,
        intervention=choice(Intervention, fields["intervention"], "intervention"),
        baseline=parse_cohort(fields["baseline"], "baseline", unit, design, base),
        candidate=parse_cohort(fields["candidate"], "candidate", unit, design, base),
    )


# Compute exact order statistics.


def median(values: Sequence[Fraction]) -> Fraction:
    ordered = sorted(values)
    middle = len(ordered) // 2
    return (ordered[middle] + ordered[~middle]) / 2


def median_interval(values: Sequence[Fraction]) -> Interval | TooFew:
    """Return the narrowest symmetric order-statistic interval that keeps the confidence.

    The interval x(k)..x(n+1-k) covers the median with probability 1 - 2 * P(Bin(n, 1/2) < k).
    """
    count = len(values)
    if count < MINIMUM_SAMPLES:
        return TooFew(count)
    ordered = sorted(values)
    rank, tail = 0, 0
    confidence = Fraction(1)
    while True:
        wider = tail + comb(count, rank)
        coverage = 1 - Fraction(2 * wider, 2**count)
        if coverage < MINIMUM_CONFIDENCE:
            return Interval(ordered[rank - 1], ordered[count - rank], confidence)
        rank, tail, confidence = rank + 1, wider, coverage


def summarize(values: Sequence[Fraction]) -> Summary:
    center = median(values)
    return Summary(
        len(values),
        center,
        median([abs(value - center) for value in values]),
        median_interval(values),
    )


def successes(cohort: Cohort) -> dict[str, Fraction]:
    return {run.label: run.value for run in cohort.runs if isinstance(run, Success)}


def failure_rate(cohort: Cohort) -> Fraction | None:
    """Return failed / (successful + failed), or None when no run finished."""
    failed = sum(isinstance(run, Failed) for run in cohort.runs)
    finished = failed + len(successes(cohort))
    return Fraction(failed, finished) if finished else None


def cancellation_rate(cohort: Cohort) -> Fraction | None:
    """Return cancelled / all attempts, or None when there was no attempt."""
    cancelled = sum(isinstance(run, Cancelled) for run in cohort.runs)
    return Fraction(cancelled, len(cohort.runs)) if cohort.runs else None


# Decide.


def check_comparable(experiment: Experiment) -> None:
    baseline, candidate = experiment.baseline, experiment.candidate
    before, after = baseline.identity, candidate.identity
    changed = {
        name
        for name, left, right in (
            ("revision", before.revision, after.revision),
            ("scenario", before.scenario, after.scenario),
            ("invocation", before.invocation, after.invocation),
        )
        if left != right
    }
    if changed != {experiment.intervention.value}:
        detail = (
            f"only the {experiment.intervention} may differ, and it must differ; "
            f"different fields: {', '.join(sorted(changed)) or 'none'}"
        )
        raise EvidenceError(Gap.COHORTS_NOT_COMPARABLE, detail)
    if (
        isinstance(baseline.source, ProfilerSource)
        and isinstance(candidate.source, ProfilerSource)
        and (baseline.source.tasks, baseline.source.sample)
        != (candidate.source.tasks, candidate.source.sample)
    ):
        detail = "the gradle-profiler columns differ in tasks or sample"
        raise EvidenceError(Gap.COHORTS_NOT_COMPARABLE, detail)


def check_pairs(experiment: Experiment) -> None:
    before = Counter(run.label for run in experiment.baseline.runs)
    after = Counter(run.label for run in experiment.candidate.runs)
    unmatched = sorted(
        label for label in before.keys() | after.keys() if (before[label], after[label]) != (1, 1)
    )
    if unmatched:
        detail = f"each pair needs one sample per cohort; unmatched: {', '.join(unmatched)}"
        raise EvidenceError(Gap.UNEQUAL_PAIRS, detail)


def compare(experiment: Experiment) -> Comparison:
    check_comparable(experiment)
    for name, cohort in (("baseline", experiment.baseline), ("candidate", experiment.candidate)):
        if not cohort.runs:
            raise EvidenceError(Gap.EMPTY_COHORT, f"{name} has no samples")
    before, after = successes(experiment.baseline), successes(experiment.candidate)
    match experiment.design:
        case Design.PAIRED:
            check_pairs(experiment)
            pairs = [(before[label], after[label]) for label in before if label in after]
            if not pairs:
                detail = "no pair has two successful samples"
                raise EvidenceError(Gap.NO_SUCCESSFUL_SAMPLE, detail)
            return PairedComparison(
                summarize([left for left, _ in pairs]),
                summarize([right for _, right in pairs]),
                summarize([right - left for left, right in pairs]),
            )
        case Design.INDEPENDENT:
            if not before or not after:
                detail = f"{'candidate' if before else 'baseline'} has no successful sample"
                raise EvidenceError(Gap.NO_SUCCESSFUL_SAMPLE, detail)
            return IndependentComparison(
                summarize(list(before.values())), summarize(list(after.values()))
            )
        case _:
            assert_never(experiment.design)


def threshold(minimum: MinimumEffect, baseline: Fraction) -> Fraction:
    match minimum.kind:
        case EffectKind.ABSOLUTE:
            return minimum.value
        case EffectKind.PERCENT:
            if baseline == 0:
                detail = "a zero baseline median has no percent change; declare an absolute minimum"
                raise EvidenceError(Gap.ZERO_BASELINE, detail)
            return baseline * minimum.value / 100
        case _:
            assert_never(minimum.kind)


def precedes(left: Interval, right: Interval) -> bool:
    return left.upper < right.lower


def position(comparison: Comparison) -> Position | TooFew:
    match comparison:
        case IndependentComparison(baseline=Summary(interval=before)):
            after = comparison.candidate.interval
        case PairedComparison(deltas=Summary(interval=after)):
            before = Interval(Fraction(0), Fraction(0), Fraction(1))
        case _:
            assert_never(comparison)
    if isinstance(before, TooFew):
        return before
    if isinstance(after, TooFew):
        return after
    if precedes(after, before):
        return Position.BELOW
    return Position.ABOVE if precedes(before, after) else Position.OVERLAPS


def exceeds(left: Fraction | None, right: Fraction | None) -> bool:
    return left is not None and right is not None and left > right


def claim_improvement(experiment: Experiment) -> Verdict:
    before, after = experiment.baseline, experiment.candidate
    # A failure is an observed defect, so its reason precedes the missing evidence.
    if exceeds(failure_rate(after), failure_rate(before)):
        return Inconclusive(Doubt.CANDIDATE_FAILS_MORE_OFTEN)
    if exceeds(cancellation_rate(after), cancellation_rate(before)):
        return Inconclusive(Doubt.CANDIDATE_CANCELLED_MORE_OFTEN)
    return Improvement()


def claim_regression(experiment: Experiment) -> Verdict:
    if exceeds(cancellation_rate(experiment.baseline), cancellation_rate(experiment.candidate)):
        return Inconclusive(Doubt.BASELINE_CANCELLED_MORE_OFTEN)
    return Regression()


def decide(experiment: Experiment, comparison: Comparison, minimum: Fraction) -> Verdict:
    place = position(comparison)
    match place:
        case TooFew():
            return Inconclusive(Doubt.TOO_FEW_SAMPLES)
        case Position.OVERLAPS:
            return Inconclusive(Doubt.UNCERTAINTY_OVERLAPS)
        case Position.BELOW | Position.ABOVE:
            pass
        case _:
            assert_never(place)
    if abs(comparison.delta) < minimum:
        return Inconclusive(Doubt.BELOW_MINIMUM_EFFECT)
    match experiment.direction:
        case Direction.LOWER:
            better = place is Position.BELOW
        case Direction.HIGHER:
            better = place is Position.ABOVE
        case _:
            assert_never(experiment.direction)
    return claim_improvement(experiment) if better else claim_regression(experiment)


# Render.


def render_source(source: Source) -> Json:
    match source:
        case RawSource():
            return {"kind": "samples"}
        case ProfilerSource(scenario, tool, tasks, sample):
            return {
                "kind": "gradle_profiler_csv",
                "scenario": scenario,
                "tool": tool,
                "tasks": tasks,
                "sample": sample,
            }
        case _:
            assert_never(source)


def render_cohort(cohort: Cohort) -> dict[str, Json]:
    rate, cancelled_rate = failure_rate(cohort), cancellation_rate(cohort)
    return {
        "identity": {
            "revision": cohort.identity.revision,
            "scenario": cohort.identity.scenario,
            "invocation": cohort.identity.invocation,
        },
        "source": render_source(cohort.source),
        "attempts": len(cohort.runs),
        "successful": len(successes(cohort)),
        "failed": [run.label for run in cohort.runs if isinstance(run, Failed)],
        "cancelled": [run.label for run in cohort.runs if isinstance(run, Cancelled)],
        "failure_rate": None if rate is None else float(rate),
        "cancellation_rate": None if cancelled_rate is None else float(cancelled_rate),
    }


def render_summary(summary: Summary) -> dict[str, Json]:
    match summary.interval:
        case Interval(lower, upper, confidence):
            interval: Json = {
                "lower": float(lower),
                "upper": float(upper),
                "confidence": float(confidence),
            }
        case TooFew():
            interval = None
        case _:
            assert_never(summary.interval)
    return {
        "compared": summary.count,
        "median": float(summary.median),
        "mad": float(summary.mad),
        "median_interval": interval,
    }


def render_effect(comparison: Comparison) -> dict[str, Json]:
    base = comparison.baseline.median
    effect: dict[str, Json] = {
        "delta": float(comparison.delta),
        "percent_change": None if base == 0 else float(100 * comparison.delta / base),
    }
    match comparison:
        case IndependentComparison():
            return effect
        case PairedComparison(deltas=deltas):
            return effect | {"paired_deltas": render_summary(deltas)}
        case _:
            assert_never(comparison)


def assess(experiment: Experiment) -> Report:
    cohorts = {
        "baseline": render_cohort(experiment.baseline),
        "candidate": render_cohort(experiment.candidate),
    }
    minimum: dict[str, Json] = {
        "kind": experiment.minimum.kind,
        "value": float(experiment.minimum.value),
    }
    evidence: dict[str, Json] = {
        "metric": experiment.metric,
        "unit": experiment.unit,
        "direction": experiment.direction,
        "design": experiment.design,
        "intervention": experiment.intervention,
        "minimum_effect": minimum,
        **cohorts,
    }
    try:
        comparison = compare(experiment)
        evidence |= {
            "baseline": cohorts["baseline"] | render_summary(comparison.baseline),
            "candidate": cohorts["candidate"] | render_summary(comparison.candidate),
            "effect": render_effect(comparison),
        }
        required = threshold(experiment.minimum, comparison.baseline.median)
    except EvidenceError as error:
        return Report(Unavailable(error.gap, error.detail), evidence)
    evidence |= {"minimum_effect": minimum | {"in_metric_unit": float(required)}}
    return Report(decide(experiment, comparison, required), evidence)


def assess_file(path: Path) -> Report:
    try:
        experiment = parse_experiment(read_text(path, "input"), path.parent)
    except EvidenceError as error:
        return Report(Unavailable(error.gap, error.detail), {})
    return assess(experiment)


def render(report: Report) -> tuple[dict[str, Json], int]:
    match report.verdict:
        case Improvement():
            head, status = {"type": Outcome.IMPROVEMENT_DEMONSTRATED}, 0
        case Regression():
            head, status = {"type": Outcome.REGRESSION_DEMONSTRATED}, 1
        case Inconclusive(reason):
            head, status = {"type": Outcome.INCONCLUSIVE, "reason": reason}, 1
        case Unavailable(reason, detail):
            head = {"type": Outcome.EVIDENCE_UNAVAILABLE, "reason": reason, "detail": detail}
            status = 2
        case _:
            assert_never(report.verdict)
    return {"schema_version": SCHEMA_VERSION, **head, **report.evidence}, status


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    _ = parser.add_argument("input", type=Path, help="JSON file with both cohorts")
    path: Path = parser.parse_args(arguments).input
    document, status = render(assess_file(path))
    print(json.dumps(document))
    if "detail" in document:
        print(document["detail"], file=sys.stderr)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
