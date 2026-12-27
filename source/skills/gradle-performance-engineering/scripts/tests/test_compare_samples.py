"""Check the verdicts against counted probabilities and real gradle-profiler output.

gradle-profiler 0.26.0 with Gradle 8.14.3 wrote every file in `fixtures/`, unchanged:
- `benchmark.csv`: `before` sleeps 400 ms, `after` and `after_again` are the same build, and
  `flaky` was configured for 8 iterations and failed after the sixth.
- `comma-title.csv`: one scenario title contains a comma, which the profiler does not quote.
- `long-format.csv`: the output of `--csv-format long`.
"""

import importlib.util
import json
import random
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations, product
from pathlib import Path
from typing import TypeGuard

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "compare_samples.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
SLOW = [110, 111, 112, 113, 114, 115]
FAST = [90, 91, 92, 93, 94, 95]
IMPROVED = (0, "IMPROVEMENT_DEMONSTRATED", None)
REGRESSED = (1, "REGRESSION_DEMONSTRATED", None)
FAILED: dict[str, object] = {"outcome": "failed"}
CANCELLED: dict[str, object] = {"outcome": "cancelled"}


def load_main() -> Callable[[Sequence[str]], int]:
    spec = importlib.util.spec_from_file_location("compare_samples", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.main


MAIN: Callable[[Sequence[str]], int] = load_main()


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


@dataclass(frozen=True, slots=True)
class Result:
    status: int
    document: Mapping[str, object]

    @property
    def verdict(self) -> tuple[int, object, object]:
        return self.status, self.document["type"], self.document.get("reason")

    def at(self, *path: str) -> object:
        value: object = self.document
        for key in path:
            assert is_object(value)
            value = value[key]
        return value


@dataclass(frozen=True, slots=True)
class Command:
    directory: Path
    capture: pytest.CaptureFixture[str]

    def text(self, content: str) -> Result:
        path = self.directory / "input.json"
        _ = path.write_text(content, encoding="utf-8")
        return self.path(path)

    def path(self, path: Path) -> Result:
        status = MAIN([str(path)])
        return Result(status, json.loads(self.capture.readouterr().out))

    def compare(self, baseline: object, candidate: object, /, **changes: object) -> Result:
        return self.text(json.dumps(experiment(baseline, candidate, **changes)))


@pytest.fixture
def command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Command:
    return Command(tmp_path, capsys)


def runs(values: Sequence[float]) -> list[dict[str, object]]:
    return [{"outcome": "success", "value": value} for value in values]


def pairs(values: Sequence[float]) -> list[dict[str, object]]:
    return [run | {"pair": f"p{index}"} for index, run in enumerate(runs(values))]


def cohort(revision: str, samples: object) -> dict[str, object]:
    identity = {"revision": revision, "scenario": "warm no-change", "invocation": "assemble"}
    return {"identity": identity, "unit": "ms", "samples": samples}


def experiment(baseline: object, candidate: object, /, **changes: object) -> dict[str, object]:
    return {
        "schema_version": 1,
        "metric": "Gradle elapsed",
        "unit": "ms",
        "direction": "lower",
        "minimum_effect": {"kind": "absolute", "value": 5},
        "design": "independent",
        "intervention": "revision",
        "baseline": cohort("a1", baseline),
        "candidate": cohort("b2", candidate),
    } | changes


def profiler(revision: str, scenario: str, **changes: object) -> dict[str, object]:
    source = {
        "path": "benchmark.csv",
        "scenario": scenario,
        "sample": "total execution time",
        "iterations": 8,
    } | changes
    result = cohort(revision, None) | {"gradle_profiler_csv": source}
    del result["samples"]
    return result


# Intervals. Reference values: 1 - 2 * P(Bin(n, 1/2) < k), summed by hand from Pascal's triangle.


@pytest.mark.parametrize(
    ("count", "rank", "confidence"),
    [
        (6, 1, 1 - 2 / 64),
        (7, 1, 1 - 2 / 128),
        (8, 1, 1 - 2 / 256),
        (9, 2, 1 - 2 * 10 / 512),
        (10, 2, 1 - 2 * 11 / 1024),
        (12, 3, 1 - 2 * 79 / 4096),
        (20, 6, 1 - 2 * 21700 / 1048576),
    ],
)
def test_median_interval_matches_binomial_table(
    command: Command, count: int, rank: int, confidence: float
) -> None:
    result = command.compare(runs(range(1, count + 1)), runs(range(1, count + 1)))
    assert result.at("baseline", "median_interval") == {
        "lower": rank,
        "upper": count + 1 - rank,
        "confidence": confidence,
    }


@pytest.mark.parametrize("count", [6, 9])
def test_paired_error_rate_equals_the_stated_confidence(command: Command, count: int) -> None:
    # With no real effect, every sign pattern of the deltas is equally likely.
    conclusive = 0
    confidence: object = None
    for signs in product((-1, 1), repeat=count):
        after = [100 + sign * (10 + index) for index, sign in enumerate(signs)]
        result = command.compare(pairs([100] * count), pairs(after), design="paired")
        conclusive += result.document["type"] != "INCONCLUSIVE"
        confidence = result.at("effect", "paired_deltas", "median_interval", "confidence")
    assert 1 - conclusive / 2**count == confidence


def test_one_distribution_is_almost_always_inconclusive(command: Command) -> None:
    # Every split of the twelve ranks is equally likely. The swap test covers the mirrored half.
    verdicts: list[object] = []
    for others in combinations(range(1, 12), 5):
        before = [0, *others]
        after = [value for value in range(12) if value not in before]
        result = command.compare(
            runs(before), runs(after), minimum_effect={"kind": "absolute", "value": 0.001}
        )
        verdicts.append(result.document["type"])
    assert len(verdicts) == 462
    assert verdicts.count("INCONCLUSIVE") == 461
    assert verdicts.count("REGRESSION_DEMONSTRATED") == 1


# Verdicts.


def test_direction_and_cohort_swap(command: Command) -> None:
    assert command.compare(runs(SLOW), runs(FAST)).verdict == IMPROVED
    assert command.compare(runs(FAST), runs(SLOW)).verdict == REGRESSED
    assert command.compare(runs(SLOW), runs(FAST), direction="higher").verdict == REGRESSED
    assert command.compare(runs(FAST), runs(SLOW), direction="higher").verdict == IMPROVED


@pytest.mark.parametrize("design", ["paired", "independent"])
def test_swap_mirrors_and_order_does_not_matter(command: Command, design: str) -> None:
    mirror = {
        "IMPROVEMENT_DEMONSTRATED": "REGRESSION_DEMONSTRATED",
        "REGRESSION_DEMONSTRATED": "IMPROVEMENT_DEMONSTRATED",
        "INCONCLUSIVE": "INCONCLUSIVE",
    }
    source = random.Random(20261222)  # noqa: S311 - A fixed seed makes repeatable test data.
    seen: set[object] = set()
    for _ in range(60):
        shift = source.choice([-30, 0, 30])
        make = pairs if design == "paired" else runs
        before = make([source.randint(80, 120) for _ in range(8)])
        after = make([source.randint(80, 120) + shift for _ in range(8)])
        result = command.compare(before, after, design=design)
        swapped = command.compare(after, before, design=design)
        shuffled = command.compare(source.sample(before, 8), source.sample(after, 8), design=design)
        assert shuffled == result
        assert swapped.document["type"] == mirror[str(result.document["type"])]
        assert swapped.document.get("reason") == result.document.get("reason")
        seen.add(result.document["type"])
    assert seen == set(mirror)


def test_touching_intervals_overlap(command: Command) -> None:
    after = [90, 90, 90, 90, 90, 109]
    assert command.compare(runs(SLOW), runs(after)).verdict == IMPROVED
    assert command.compare(runs(SLOW), runs([*after[:5], 110])).verdict == (
        1,
        "INCONCLUSIVE",
        "UNCERTAINTY_OVERLAPS",
    )


def test_paired_deltas_find_an_effect_that_cohort_noise_hides(command: Command) -> None:
    before = [100, 200, 300, 400, 500, 600]
    after = [value - 10 for value in before]
    paired = command.compare(pairs(before), pairs(after), design="paired")
    assert paired.verdict == IMPROVED
    assert paired.at("effect", "paired_deltas", "median_interval", "upper") == -10
    assert command.compare(runs(before), runs(after)).verdict == (
        1,
        "INCONCLUSIVE",
        "UNCERTAINTY_OVERLAPS",
    )
    zero = command.compare(pairs(before), pairs([*after[:5], 600]), design="paired")
    assert zero.verdict == (1, "INCONCLUSIVE", "UNCERTAINTY_OVERLAPS")


@pytest.mark.parametrize("design", ["paired", "independent"])
def test_five_samples_cannot_demonstrate(command: Command, design: str) -> None:
    make = pairs if design == "paired" else runs
    result = command.compare(make(SLOW[:5]), make([1, 1, 1, 1, 1]), design=design)
    assert result.verdict == (1, "INCONCLUSIVE", "TOO_FEW_SAMPLES")
    assert result.at("baseline", "median_interval") is None


@pytest.mark.parametrize(
    ("minimum", "verdict"),
    [
        ({"kind": "absolute", "value": 20}, IMPROVED),
        ({"kind": "absolute", "value": 20.0001}, (1, "INCONCLUSIVE", "BELOW_MINIMUM_EFFECT")),
        ({"kind": "percent", "value": 17.7}, IMPROVED),
        ({"kind": "percent", "value": 17.8}, (1, "INCONCLUSIVE", "BELOW_MINIMUM_EFFECT")),
    ],
)
def test_minimum_effect(command: Command, minimum: object, verdict: object) -> None:
    result = command.compare(runs(SLOW), runs(FAST), minimum_effect=minimum)
    assert result.verdict == verdict
    assert result.at("effect", "delta") == -20
    assert result.at("effect", "percent_change") == -100 * 20 / 112.5


def test_minimum_effect_uses_exact_decimals(command: Command) -> None:
    # In binary floating point, 0.3 - 0.1 is less than 0.2.
    result = command.compare(
        runs([0.3] * 6), runs([0.1] * 6), minimum_effect={"kind": "absolute", "value": 0.2}
    )
    assert result.verdict == IMPROVED


def test_zero_baseline_has_no_percent_change(command: Command) -> None:
    result = command.compare(runs([0] * 6), runs(FAST))
    assert result.verdict == REGRESSED
    assert result.at("effect", "percent_change") is None
    percent = command.compare(
        runs([0] * 6), runs(FAST), minimum_effect={"kind": "percent", "value": 5}
    )
    assert percent.verdict == (2, "EVIDENCE_UNAVAILABLE", "ZERO_BASELINE")


def test_candidate_that_fails_more_is_no_improvement(command: Command) -> None:
    result = command.compare([*runs(SLOW), CANCELLED], [*runs(FAST), FAILED, FAILED, CANCELLED])
    assert result.verdict == (1, "INCONCLUSIVE", "CANDIDATE_FAILS_MORE_OFTEN")
    assert result.at("baseline", "failure_rate") == 0
    assert result.at("candidate", "failure_rate") == 0.25
    assert result.at("candidate", "attempts") == 9
    assert result.at("candidate", "failed") == ["7", "8"]
    assert result.at("candidate", "cancelled") == ["9"]
    equal = command.compare([*runs(SLOW), FAILED], [*runs(FAST), FAILED])
    assert equal.verdict == IMPROVED
    slower = command.compare(runs(FAST), [*runs(SLOW), FAILED])
    assert slower.verdict == REGRESSED


def test_faster_cohort_that_is_cancelled_more_proves_nothing(command: Command) -> None:
    # A timeout removes slow runs, so the surviving runs of either cohort look faster.
    candidate = (1, "INCONCLUSIVE", "CANDIDATE_CANCELLED_MORE_OFTEN")
    baseline = (1, "INCONCLUSIVE", "BASELINE_CANCELLED_MORE_OFTEN")
    result = command.compare([*runs(SLOW), CANCELLED], [*runs(FAST), CANCELLED, CANCELLED])
    assert result.verdict == candidate
    assert result.at("baseline", "cancellation_rate") == 1 / 7
    assert result.at("candidate", "cancellation_rate") == 0.25
    assert command.compare([*runs(FAST), CANCELLED], runs(SLOW)).verdict == baseline
    throughput = command.compare([*runs(SLOW), CANCELLED], runs(FAST), direction="higher")
    assert throughput.verdict == baseline


def test_equal_or_opposite_cancellation_keeps_the_verdict(command: Command) -> None:
    assert command.compare([*runs(SLOW), CANCELLED], [*runs(FAST), CANCELLED]).verdict == IMPROVED
    assert command.compare([*runs(SLOW), CANCELLED], runs(FAST)).verdict == IMPROVED
    assert command.compare(runs(FAST), [*runs(SLOW), CANCELLED]).verdict == REGRESSED
    # The denominator is every attempt. Without the failed run, both rates would be 1/7.
    diluted = command.compare([*runs(SLOW), FAILED, CANCELLED], [*runs(FAST), CANCELLED])
    assert diluted.verdict == (1, "INCONCLUSIVE", "CANDIDATE_CANCELLED_MORE_OFTEN")


def test_failure_reason_precedes_cancellation(command: Command) -> None:
    result = command.compare(runs(SLOW), [*runs(FAST), FAILED, CANCELLED])
    assert result.verdict == (1, "INCONCLUSIVE", "CANDIDATE_FAILS_MORE_OFTEN")


@pytest.mark.parametrize(
    ("lost_before", "lost_after", "verdict"),
    [
        ((), (6,), (1, "INCONCLUSIVE", "CANDIDATE_CANCELLED_MORE_OFTEN")),
        ((6,), (), IMPROVED),
        ((6,), (7,), IMPROVED),
    ],
)
def test_cancelled_run_removes_its_pair(
    command: Command, lost_before: tuple[int, ...], lost_after: tuple[int, ...], verdict: object
) -> None:
    before, after = pairs([*SLOW, 1, 1]), pairs([*FAST, 1, 1])
    for index in lost_before:
        before[index] = CANCELLED | {"pair": f"p{index}"}
    for index in lost_after:
        after[index] = CANCELLED | {"pair": f"p{index}"}
    kept = [index for index in range(8) if index < 6 or index in lost_before + lost_after]
    result = command.compare(
        [before[index] for index in kept], [after[index] for index in kept], design="paired"
    )
    assert result.verdict == verdict
    assert result.at("effect", "paired_deltas", "compared") == 6


def test_failed_run_removes_its_pair(command: Command) -> None:
    before, after = pairs([*SLOW, 1]), pairs([*FAST, 1])
    after[6] = FAILED | {"pair": "p6"}
    before[6] = FAILED | {"pair": "p6"}
    result = command.compare(before, after, design="paired")
    assert result.verdict == IMPROVED
    assert result.at("effect", "paired_deltas", "compared") == 6


# Unusable evidence.


@pytest.mark.parametrize(
    ("samples", "reason"),
    [
        ([], "EMPTY_COHORT"),
        ([FAILED] * 6, "NO_SUCCESSFUL_SAMPLE"),
        (runs([*FAST[:5], -1]), "NEGATIVE_VALUE"),
        (runs([*FAST[:5], float("nan")]), "INVALID_NUMBER"),
        (runs([*FAST[:5], float("inf")]), "INVALID_NUMBER"),
        ([{"outcome": "success", "value": "90"}], "INVALID_NUMBER"),
        ([{"outcome": "success", "value": True}], "INVALID_NUMBER"),
        ([{"outcome": "success"}], "MALFORMED_INPUT"),
        ([{"outcome": "timeout", "value": 90}], "MALFORMED_INPUT"),
        ([{"outcome": "failed", "value": -1}], "NEGATIVE_VALUE"),
        ({}, "MALFORMED_INPUT"),
    ],
)
def test_unusable_samples(command: Command, samples: object, reason: str) -> None:
    assert command.compare(runs(SLOW), samples).verdict == (2, "EVIDENCE_UNAVAILABLE", reason)


@pytest.mark.parametrize("exponent", ["1e101", "1e-101", "1e999999999", "1e99999999999999999999"])
def test_absurd_exponents_are_not_measurements(command: Command, exponent: str) -> None:
    content = json.dumps(experiment(runs(SLOW), runs([12345])))
    result = command.text(content.replace("12345", exponent))
    assert result.verdict == (2, "EVIDENCE_UNAVAILABLE", "INVALID_NUMBER")


@pytest.mark.parametrize("labels", ["abcdex", "abcdee", "abcde"])
def test_unequal_pairs(command: Command, labels: str) -> None:
    before = [run | {"pair": label} for run, label in zip(runs(SLOW), "abcdef", strict=True)]
    after = [run | {"pair": label} for run, label in zip(runs(FAST), labels, strict=False)]
    result = command.compare(before, after, design="paired")
    assert result.verdict == (2, "EVIDENCE_UNAVAILABLE", "UNEQUAL_PAIRS")


@pytest.mark.parametrize(
    ("intervention", "changes", "accepted"),
    [
        ("revision", {"revision": "b2"}, True),
        ("revision", {}, False),
        ("revision", {"revision": "b2", "scenario": "cold"}, False),
        ("revision", {"revision": "b2", "invocation": "test"}, False),
        ("invocation", {"invocation": "assemble --parallel"}, True),
        ("invocation", {"revision": "b2"}, False),
    ],
)
def test_only_the_named_intervention_may_differ(
    command: Command, intervention: str, changes: dict[str, str], *, accepted: bool
) -> None:
    identity = {"revision": "a1", "scenario": "warm no-change", "invocation": "assemble"}
    candidate = cohort("b2", runs(FAST)) | {"identity": identity | changes}
    result = command.compare(runs(SLOW), None, candidate=candidate, intervention=intervention)
    assert result.verdict == (
        IMPROVED if accepted else (2, "EVIDENCE_UNAVAILABLE", "COHORTS_NOT_COMPARABLE")
    )


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"minimum_effect": None}, "MALFORMED_INPUT"),
        ({"minimum_effect": {"kind": "percent", "value": 0}}, "MALFORMED_INPUT"),
        ({"schema_version": 2}, "MALFORMED_INPUT"),
        ({"note": "typo"}, "MALFORMED_INPUT"),
        ({"metric": " "}, "MALFORMED_INPUT"),
        ({"design": "paired"}, "MALFORMED_INPUT"),
        ({"unit": "s"}, "MIXED_UNITS"),
    ],
)
def test_unusable_declaration(command: Command, changes: dict[str, object], reason: str) -> None:
    result = command.compare(runs(SLOW), runs(FAST), **changes)
    assert result.verdict == (2, "EVIDENCE_UNAVAILABLE", reason)


def test_minimum_effect_is_required(command: Command) -> None:
    document = experiment(runs(SLOW), runs(FAST))
    del document["minimum_effect"]
    result = command.text(json.dumps(document))
    assert result.verdict == (2, "EVIDENCE_UNAVAILABLE", "MALFORMED_INPUT")
    assert result.document["detail"] == "input: missing minimum_effect"


@pytest.mark.parametrize("content", ["", "[]", "{", "[" * 200000])
def test_malformed_document(command: Command, content: str) -> None:
    result = command.text(content)
    assert result.verdict == (2, "EVIDENCE_UNAVAILABLE", "MALFORMED_INPUT")


def test_repeated_key_is_ambiguous(command: Command) -> None:
    content = json.dumps(experiment(runs(SLOW), runs(FAST)))
    result = command.text(content.replace("{", '{"direction": "higher", ', 1))
    assert result.verdict == (2, "EVIDENCE_UNAVAILABLE", "MALFORMED_INPUT")


def test_unreadable_input(command: Command) -> None:
    unavailable = (2, "EVIDENCE_UNAVAILABLE", "INPUT_UNREADABLE")
    assert command.path(command.directory / "missing.json").verdict == unavailable
    result = command.compare(None, None, baseline=profiler("a1", "before"))
    assert result.verdict == unavailable


# gradle-profiler output.


def test_profiler_csv(command: Command) -> None:
    _ = shutil.copy(FIXTURES / "benchmark.csv", command.directory)
    faster = command.compare(
        None, None, baseline=profiler("a1", "before"), candidate=profiler("b2", "after")
    )
    assert faster.verdict == IMPROVED
    # The sorted measured `before` column: 545.70, 601.05, 608.30, 615.36, 636.74, 656.54, ...
    assert faster.at("baseline", "median") == 626.05
    assert faster.at("baseline", "median_interval", "lower") == 545.7
    assert faster.at("baseline", "successful") == 8
    assert faster.at("baseline", "source", "tasks") == "work"
    same = command.compare(
        None, None, baseline=profiler("a1", "after"), candidate=profiler("b2", "after_again")
    )
    assert same.verdict == (1, "INCONCLUSIVE", "UNCERTAINTY_OVERLAPS")


@pytest.mark.parametrize(
    ("scenario", "changes", "reason"),
    [
        ("flaky", {}, "INCOMPLETE_BENCHMARK"),
        # The configured count is a claim. A false claim leaves the task mismatch.
        ("flaky", {"iterations": 6}, "COHORTS_NOT_COMPARABLE"),
        ("after", {"sample": "garbage collection time"}, "COHORTS_NOT_COMPARABLE"),
        ("after", {"sample": "local build cache size"}, "MALFORMED_INPUT"),
        ("absent", {}, "MALFORMED_INPUT"),
        ("after", {"tool": "Gradle 9.0"}, "MALFORMED_INPUT"),
        ("no_change", {"path": "comma-title.csv", "iterations": 6}, "MALFORMED_INPUT"),
        ("after", {"path": "long-format.csv"}, "MALFORMED_INPUT"),
        ("after", {"path": "bad\0name"}, "MALFORMED_INPUT"),
    ],
)
def test_unusable_profiler_csv(
    command: Command, scenario: str, changes: dict[str, object], reason: str
) -> None:
    for fixture in FIXTURES.iterdir():
        _ = shutil.copy(fixture, command.directory)
    result = command.compare(
        None,
        None,
        baseline=profiler("a1", "before"),
        candidate=profiler("b2", scenario, **changes),
    )
    assert result.verdict == (2, "EVIDENCE_UNAVAILABLE", reason)


def test_profiler_csv_has_milliseconds_and_no_pairs(command: Command) -> None:
    _ = shutil.copy(FIXTURES / "benchmark.csv", command.directory)
    before, after = profiler("a1", "before"), profiler("b2", "after")
    seconds = command.compare(
        None, None, unit="s", baseline=before | {"unit": "s"}, candidate=after | {"unit": "s"}
    )
    assert seconds.verdict == (2, "EVIDENCE_UNAVAILABLE", "MIXED_UNITS")
    paired = command.compare(None, None, design="paired", baseline=before, candidate=after)
    assert paired.verdict == (2, "EVIDENCE_UNAVAILABLE", "MALFORMED_INPUT")


def test_command_line(tmp_path: Path) -> None:
    path = tmp_path / "mesures d'été; $HOME.json"
    _ = path.write_text(json.dumps(experiment(runs(SLOW), runs(FAST))))
    result = subprocess.run(
        ["uv", "run", "--locked", "--script", SCRIPT, path],
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
    )
    document = json.loads(result.stdout)
    assert (result.returncode, document["schema_version"], document["type"]) == (
        0,
        1,
        "IMPROVEMENT_DEMONSTRATED",
    )
