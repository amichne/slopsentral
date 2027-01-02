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
"""Freeze the plan of an experiment before its run, and judge the results against that plan.

`check PLAN` reads the plan. READY prints the digest. Commit the plan and the digest before the run.

`judge PLAN RESULTS... --frozen DIGEST` compares measured values with the limits of the plan. Each RESULTS
file is one JSON object from metric to number, and no metric stands in two files. Each hypothesis gets one verdict:
- SUPPORTED: the metric is at or past the success limit, and every guard holds.
- REFUTED: the metric is at or past the failure limit.
- GUARD_BROKEN: the success limit is met, but a guard is not.
- INCONCLUSIVE: the metric is between the two limits.
- NOT_MEASURED: RESULTS does not hold the metric or a guard. `missing` names each one.

The command does not establish that the data are correct, that the arms had the same load, or that the
plan was committed before the run. Git shows the last one.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Never, TypeGuard, assert_never, override

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

SCHEMA_VERSION = 1


class Outcome(StrEnum):
    READY = "READY"
    JUDGED = "JUDGED"
    INVALID_PLAN = "INVALID_PLAN"
    INVALID_RESULTS = "INVALID_RESULTS"
    PLAN_CHANGED = "PLAN_CHANGED"
    UNREADABLE_INPUT = "UNREADABLE_INPUT"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"


class Verdict(StrEnum):
    SUPPORTED = "SUPPORTED"
    REFUTED = "REFUTED"
    GUARD_BROKEN = "GUARD_BROKEN"
    INCONCLUSIVE = "INCONCLUSIVE"
    NOT_MEASURED = "NOT_MEASURED"


class Better(StrEnum):
    HIGHER = "higher"
    LOWER = "lower"


class RejectedError(Exception):
    """The input cannot support an answer; `outcome` names the reason."""

    def __init__(self, outcome: Outcome, detail: str) -> None:
        super().__init__(detail)
        self.outcome: Outcome = outcome
        self.detail: str = detail


@dataclass(frozen=True, slots=True)
class Limit:
    """`value` or better passes."""

    metric: str
    better: Better
    value: float

    def holds(self, measured: float) -> bool:
        match self.better:
            case Better.HIGHER:
                return measured >= self.value
            case Better.LOWER:
                return measured <= self.value
            case _:
                assert_never(self.better)


@dataclass(frozen=True, slots=True)
class Hypothesis:
    name: str
    success: Limit
    # At this value or worse, the claim is false.
    failure: float
    guards: tuple[Limit, ...]


@dataclass(frozen=True, slots=True)
class Plan:
    hypotheses: tuple[Hypothesis, ...]
    digest: str


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def is_array(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


class Fields:
    """One object of the plan. Each key is read once, and a key that nobody read is a mistake."""

    def __init__(self, where: str, value: object) -> None:
        if not is_object(value):
            raise RejectedError(Outcome.INVALID_PLAN, f"{where} must be an object")
        self.where: str = where
        self.left: dict[str, object] = dict(value)

    def refuse(self, key: str, need: str) -> RejectedError:
        return RejectedError(Outcome.INVALID_PLAN, f"{self.where}.{key} must be {need}")

    def take(self, key: str) -> object:
        if key not in self.left:
            raise self.refuse(key, "present")
        return self.left.pop(key)

    def text(self, key: str) -> str:
        value = self.take(key)
        if not isinstance(value, str) or not value.strip():
            raise self.refuse(key, "a text")
        return value

    def texts(self, key: str, least: int) -> tuple[str, ...]:
        value = self.take(key)
        found = (
            [item for item in value if isinstance(item, str) and item.strip()]
            if is_array(value)
            else []
        )
        if not is_array(value) or len(found) != len(value) or len(found) < least:
            raise self.refuse(key, f"a list of at least {least} texts")
        return tuple(found)

    def number(self, key: str) -> float:
        value = self.take(key)
        if (
            isinstance(value, bool)
            or not isinstance(value, int | float)
            or not math.isfinite(value)
        ):
            raise self.refuse(key, "a finite number")
        return float(value)

    def better(self, key: str) -> Better:
        value = self.text(key)
        for one in Better:
            if one.value == value:
                return one
        raise self.refuse(key, "higher or lower")

    def items(self, key: str) -> tuple[object, ...]:
        value = self.take(key)
        if not is_array(value):
            raise self.refuse(key, "a list")
        return tuple(value)

    def done(self) -> None:
        if self.left:
            raise RejectedError(
                Outcome.INVALID_PLAN,
                f"{self.where} has the unknown keys {', '.join(sorted(self.left))}",
            )


def read_guard(where: str, value: object) -> Limit:
    fields = Fields(where, value)
    guard = Limit(fields.text("metric"), fields.better("better"), fields.number("limit"))
    fields.done()
    return guard


def read_hypothesis(where: str, value: object) -> Hypothesis:
    fields = Fields(where, value)
    name = fields.text("id")
    _ = fields.text("claim")
    _ = fields.text("because")
    success = Limit(fields.text("metric"), fields.better("better"), fields.number("success"))
    failure = fields.number("failure")
    guards = tuple(
        read_guard(f"{where}.guards[{at}]", item) for at, item in enumerate(fields.items("guards"))
    )
    fields.done()
    if success.holds(failure):
        raise RejectedError(Outcome.INVALID_PLAN, f"{where}.failure must be worse than success")
    return Hypothesis(name, success, failure, guards)


def read_plan(text: str) -> Plan:
    try:
        document: object = json.loads(text)
    except ValueError as error:
        raise RejectedError(Outcome.INVALID_PLAN, str(error)) from None
    fields = Fields("plan", document)
    if fields.take("schemaVersion") != SCHEMA_VERSION:
        msg = "schemaVersion"
        raise fields.refuse(msg, str(SCHEMA_VERSION))
    for key in ("intent", "decision"):
        _ = fields.text(key)
    # What the authors already saw. A hypothesis that restates it has no evidence from this run.
    _ = fields.texts("seenBefore", 0)
    data = Fields("plan.data", fields.take("data"))
    _ = data.text("source")
    for key, least in (("procedure", 1), ("held", 1), ("excluded", 0), ("assumptions", 0)):
        _ = data.texts(key, least)
    data.done()
    _ = fields.text("stop")
    hypotheses = tuple(
        read_hypothesis(f"plan.hypotheses[{at}]", item)
        for at, item in enumerate(fields.items("hypotheses"))
    )
    fields.done()
    names = [one.name for one in hypotheses]
    if not names or len(set(names)) != len(names):
        raise RejectedError(
            Outcome.INVALID_PLAN,
            "plan.hypotheses must have at least one item, each with its own id",
        )
    canonical = json.dumps(document, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return Plan(hypotheses, hashlib.sha256(canonical.encode()).hexdigest())


def read_results(text: str) -> dict[str, float]:
    try:
        document: object = json.loads(text)
    except ValueError as error:
        raise RejectedError(Outcome.INVALID_RESULTS, str(error)) from None
    if not is_object(document):
        raise RejectedError(
            Outcome.INVALID_RESULTS, "the results must be one object from metric to number"
        )
    found = {
        key: float(value)
        for key, value in document.items()
        if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
    }
    if len(found) != len(document):
        wrong = ", ".join(sorted(document.keys() - found.keys()))
        raise RejectedError(Outcome.INVALID_RESULTS, f"not a finite number: {wrong}")
    return found


def verdict(one: Hypothesis, results: Mapping[str, float]) -> Verdict:
    limits = (one.success, *one.guards)
    if any(limit.metric not in results for limit in limits):
        return Verdict.NOT_MEASURED
    value = results[one.success.metric]
    if one.success.holds(value):
        return (
            Verdict.SUPPORTED
            if all(guard.holds(results[guard.metric]) for guard in one.guards)
            else Verdict.GUARD_BROKEN
        )
    worse = value <= one.failure if one.success.better is Better.HIGHER else value >= one.failure
    return Verdict.REFUTED if worse else Verdict.INCONCLUSIVE


def judge(plan: Plan, results: Mapping[str, float]) -> list[dict[str, object]]:
    return [
        {
            "id": one.name,
            "verdict": verdict(one, results).value,
            "metric": one.success.metric,
            "value": results.get(one.success.metric),
            "success": one.success.value,
            "failure": one.failure,
            "guards": [
                {"metric": guard.metric, "value": results[guard.metric], "limit": guard.value, "holds": guard.holds(results[guard.metric])}
                for guard in one.guards if guard.metric in results
            ],
            "missing": [limit.metric for limit in (one.success, *one.guards) if limit.metric not in results],
        }
        for one in plan.hypotheses
    ]  # fmt: skip


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise RejectedError(Outcome.UNREADABLE_INPUT, f"{path}: {error}") from None


class Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> Never:
        raise RejectedError(Outcome.INVALID_ARGUMENTS, message)


def run(arguments: Sequence[str] | None) -> dict[str, object]:
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    _ = commands.add_parser("check").add_argument("plan", type=Path)
    judged = commands.add_parser("judge")
    _ = judged.add_argument("plan", type=Path)
    _ = judged.add_argument("results", type=Path, nargs="+")
    _ = judged.add_argument("--frozen", required=True, metavar="DIGEST")
    options = parser.parse_args(arguments)
    path: Path = options.plan
    plan = read_plan(read(path))
    if options.command == "check":
        return {
            "type": Outcome.READY.value,
            "digest": plan.digest,
            "hypotheses": [one.name for one in plan.hypotheses],
        }
    frozen: str = options.frozen
    if frozen != plan.digest:
        raise RejectedError(Outcome.PLAN_CHANGED, f"the plan has the digest {plan.digest}")
    paths: list[Path] = options.results
    results: dict[str, float] = {}
    for one in paths:
        found = read_results(read(one))
        if repeated := results.keys() & found.keys():
            raise RejectedError(
                Outcome.INVALID_RESULTS, f"{one} repeats {', '.join(sorted(repeated))}"
            )
        results |= found
    return {"type": Outcome.JUDGED.value, "digest": plan.digest, "verdicts": judge(plan, results)}


def main(arguments: Sequence[str] | None = None) -> int:
    try:
        answer = run(arguments)
    except RejectedError as error:
        print(json.dumps({"type": error.outcome.value, "detail": error.detail}))
        return 2
    print(json.dumps(answer, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
