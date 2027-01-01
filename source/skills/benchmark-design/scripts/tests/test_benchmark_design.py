"""The exact tests are compared with enumeration; decisions run in process on real files."""

import importlib.util
import json
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from fractions import Fraction
from itertools import combinations, product
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest

SKILL = Path(__file__).resolve().parents[2]
SCRIPT = SKILL / "scripts/benchmark_design.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("benchmark_design", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


script: ModuleType = load_script()

type Document = dict[str, object]
type Capture = pytest.CaptureFixture[str]
# The values of one metric for a case: with the base arm, and with the changed arm.
type Pair = tuple[str, str]

HARD = [f"h{index}" for index in range(8)]
EASY = [f"e{index}" for index in range(8)]


def design(metric: str = "exact") -> Document:
    return {
        "schema_version": 1,
        "alpha": 0.05,
        "repeats": 1,
        "held": {"model": "m"},
        "factors": {"tool": ["absent", "installed"], "route": ["none", "named"]},
        "arms": {
            "source": {"tool": "absent", "route": "none"},
            "tool": {"tool": "installed", "route": "none"},
        },
        "metrics": {
            "exact": {"type": "bounded", "better": "higher", "best": 1},
            "usd": {"type": "open", "better": "lower"},
        },
        "strata": {
            "hard": {"mechanism": "text misleads", "cases": HARD},
            "easy": {"mechanism": "text is enough", "cases": EASY},
        },
        "contrasts": {
            "tool": {
                "hypothesis": "identity helps where text misleads",
                "from": "source",
                "to": "tool",
                "metric": metric,
                "predictions": {"hard": "GAIN", "easy": "NONE"},
            }
        },
        "screened": ["s0"],
    }


def put(document: Document, path: str, value: object) -> Document:
    changed = cast("Document", json.loads(json.dumps(document)))
    *parents, last = path.split(".")
    held = changed
    for name in parents:
        held = cast("Document", held[name])
    held[last] = value
    return changed


def run(capsys: Capture, *arguments: str | Path) -> tuple[int, Document]:
    code = script.main([str(argument) for argument in arguments])
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    return code, cast("Document", json.loads(lines[0]))


def write(directory: Path, document: Document) -> Path:
    path = directory / "design.json"
    _ = path.write_text(json.dumps(document), encoding="utf-8")
    return path


def check(capsys: Capture, directory: Path, document: Document) -> tuple[int, Document]:
    return run(capsys, "check", write(directory, document))


def table(pairs: Mapping[str, Pair], metric: str) -> str:
    rows = ["case\tarm\trepeat\texact\tusd"]
    for case, values in pairs.items():
        for arm, value in zip(("source", "tool"), values, strict=True):
            cells = (value, "1") if metric == "exact" else ("1", value)
            rows.append("\t".join((case, arm, "1", *cells)))
    return "\n".join(rows) + "\n"


def report(
    capsys: Capture, directory: Path, pairs: Mapping[str, Pair], metric: str = "exact"
) -> tuple[Document, Document]:
    """The row of the target stratum and the row of the control strata."""
    document = design(metric)
    for stratum, first in (("hard", "h"), ("easy", "e")):
        cases = [case for case in pairs if case.startswith(first)]
        document = put(document, f"strata.{stratum}.cases", cases)
    path = write(directory, document)
    _, ready = run(capsys, "check", path)
    results = directory / "results.tsv"
    _ = results.write_text(table(pairs, metric), encoding="utf-8")
    code, found = run(capsys, "report", path, results, "--frozen", str(ready["digest"]))
    assert (code, found["type"]) == (0, "REPORTED")
    return cast("list[Document]", found["targets"])[0], cast("list[Document]", found["controls"])[0]


def spread(hard: Callable[[int], Pair], easy: Callable[[int], Pair]) -> dict[str, Pair]:
    return {
        **{case: hard(index) for index, case in enumerate(HARD)},
        **{case: easy(index) for index, case in enumerate(EASY)},
    }


def test_sign_test_equals_enumeration() -> None:
    for wins, losses in product(range(6), range(6)):
        trials = wins + losses
        distance = abs(2 * wins - trials)
        extreme = sum(
            abs(2 * sum(signs) - trials) >= distance for signs in product((0, 1), repeat=trials)
        )
        assert script.sign_p(wins, losses) == Fraction(extreme, 2**trials)


@pytest.mark.parametrize(
    ("target", "control"),
    [
        ([1, 1, 1, 0], [0, 0, 0, 0, 0]),
        ([3, 1, 4, 1, 5], [9, 2, 6]),
        ([1, 2], [3, 4, 5, 6]),
        ([2, 2, 2], [2, 2]),
        ([-1, 0, 1, 1], [-1, -1, 0, 1]),
    ],
)
def test_rank_test_equals_enumeration(target: list[int], control: list[int]) -> None:
    pooled = [*target, *control]
    ranks = [
        sum(other < value for other in pooled) + Fraction(pooled.count(value) + 1, 2)
        for value in pooled
    ]
    middle = Fraction(len(target) * (len(pooled) + 1), 2)
    distance = abs(sum(ranks[: len(target)]) - middle)
    sums = [sum(chosen) for chosen in combinations(ranks, len(target))]
    expected = Fraction(sum(abs(total - middle) >= distance for total in sums), len(sums))
    assert script.rank_p(unsolved(target), unsolved(control)) == expected


def test_the_largest_comparison_fits_in_a_small_machine() -> None:
    # Every value appears twice, which gives the most different rank sums.
    program = """
import random, resource, sys
sys.path.insert(0, sys.argv[1])
import benchmark_design as script
resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
size = script.MAXIMUM_CASES
cases = [script.Unsolved(script.Fraction(index // 2)) for index in range(size)]
random.Random(1).shuffle(cases)
assert 0 < script.rank_p(cases[: size // 2], cases[size // 2 :]) <= 1
"""
    command = [sys.executable, "-c", program, str(SCRIPT.parent)]
    done = subprocess.run(command, capture_output=True, text=True, check=False, timeout=300)
    assert (done.returncode, done.stderr) == (0, "")


def unsolved(values: Sequence[int]) -> list[object]:
    return [script.Unsolved(Fraction(value)) for value in values]


def test_holm_keeps_the_order_of_the_input() -> None:
    values = [Fraction(4, 100), Fraction(1, 100), Fraction(3, 100)]
    assert script.holm(values) == (Fraction(6, 100), Fraction(3, 100), Fraction(6, 100))


def test_the_bundled_design_is_ready(capsys: Capture) -> None:
    code, found = run(capsys, "check", SKILL / "assets/design.json")
    assert (code, found["type"], found["sessions"]) == (0, "READY", 64)
    contrasts = cast("list[Document]", found["contrasts"])
    assert [row["changes"] for row in contrasts] == [["tool"], ["route"], ["answer"]]


@pytest.mark.parametrize(
    ("path", "value", "problem"),
    [
        ("arms.tool", {"tool": "installed", "route": "named"}, "SEVERAL_FACTORS_CHANGE"),
        ("arms.tool", {"tool": "absent", "route": "none"}, "NO_FACTOR_CHANGES"),
        ("arms.guided", {"tool": "installed", "route": "named"}, "UNUSED_ARM"),
        ("contrasts.tool.predictions.easy", "UNKNOWN", "NO_CONTROL_STRATUM"),
        ("contrasts.tool.predictions.hard", "NONE", "NO_TARGET_STRATUM"),
        ("strata.hard.cases", HARD[:5], "TOO_FEW_CASES"),
        ("strata.easy.cases", EASY[:1], "TOO_FEW_CONTROLS"),
        ("strata.easy.cases", [f"e{index}" for index in range(393)], "TOO_MANY_CASES"),
        ("screened", ["h3"], "SCREENED_CASE"),
    ],
)
def test_a_design_that_cannot_prove_its_claim(
    capsys: Capture, tmp_path: Path, path: str, value: object, problem: str
) -> None:
    assert check(capsys, tmp_path, design())[0] == 0
    code, found = check(capsys, tmp_path, put(design(), path, value))
    problems = cast("list[Document]", found["problems"])
    assert (code, [row["type"] for row in problems]) == (1, [problem])


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("schema_version", 2),
        ("alpha", 1),
        ("alpha", True),
        ("repeats", 0),
        ("repeats", True),
        ("held", {}),
        ("held.model", " "),
        ("arms.tool.tool", "other"),
        ("arms.tool", {"tool": "installed"}),
        ("metrics.usd", {"type": "open", "better": "lower", "best": 0}),
        ("metrics.usd.better", "less"),
        ("metrics.usd.type", "ratio"),
        ("metrics.case", {"type": "open", "better": "lower"}),
        ("strata.hard.cases", [*HARD, "e0"]),
        ("strata.hard.cases", ["h0", "h0"]),
        ("strata.hard.cases", []),
        ("strata.hard.mechanism", ""),
        ("contrasts.tool.to", "guided"),
        ("contrasts.tool.predictions", {"hard": "GAIN"}),
        ("contrasts.tool.predictions.easy", "LOSS"),
        ("extra", 1),
    ],
)
def test_a_design_that_cannot_be_read(
    capsys: Capture, tmp_path: Path, path: str, value: object
) -> None:
    code, found = check(capsys, tmp_path, put(design(), path, value))
    assert (code, found["type"]) == (2, "INVALID_DESIGN")


@pytest.mark.parametrize("content", ["{", "[]", '{"a": 1, "a": 2}', '{"alpha": NaN}'])
def test_a_design_that_is_not_one_object(capsys: Capture, tmp_path: Path, content: str) -> None:
    path = tmp_path / "design.json"
    _ = path.write_text(content, encoding="utf-8")
    code, found = run(capsys, "check", path)
    assert (code, found["type"]) == (2, "INVALID_DESIGN")


def test_a_gain_in_the_target_alone_is_localized(capsys: Capture, tmp_path: Path) -> None:
    pairs = spread(lambda _: ("0", "1"), lambda _: ("0", "0"))
    target, controls = report(capsys, tmp_path, pairs)
    assert (target["gain"], target["place"]) == ("GAIN", "LOCALIZED")
    assert controls["control"] == "NO_CHANGE_SHOWN"


def test_an_equal_gain_everywhere_is_not_localized(capsys: Capture, tmp_path: Path) -> None:
    pairs = spread(lambda _: ("0", "1"), lambda _: ("0", "1"))
    target, controls = report(capsys, tmp_path, pairs)
    assert (target["gain"], target["place"]) == ("GAIN", "NOT_SHOWN")
    assert controls["control"] == "MOVED"


def test_solved_controls_cannot_localize_a_gain(capsys: Capture, tmp_path: Path) -> None:
    pairs = spread(lambda _: ("0", "1"), lambda _: ("1", "1"))
    target, controls = report(capsys, tmp_path, pairs)
    assert (target["gain"], target["place"]) == ("GAIN", "CONTROL_NO_HEADROOM")
    assert controls["control"] == "NO_HEADROOM"


def test_an_easy_control_does_not_localize_an_equal_repair(capsys: Capture, tmp_path: Path) -> None:
    # The change repairs three of four failures in both strata. The control only has fewer failures.
    hard: dict[str, Pair] = {f"h{i}": ("0", "0" if i % 4 == 0 else "1") for i in range(40)}
    easy: dict[str, Pair] = {
        f"e{i}": ("1", "1") if i >= 8 else ("0", "0" if i % 4 == 0 else "1") for i in range(40)
    }
    target, controls = report(capsys, tmp_path, {**hard, **easy})
    assert (target["gain"], target["place"]) == ("GAIN", "NOT_SHOWN")
    assert (controls["headroom"], controls["control"]) == (8, "MOVED")


def test_a_solved_control_does_not_change_the_comparison(capsys: Capture, tmp_path: Path) -> None:
    pairs = spread(lambda _: ("0", "1"), lambda _: ("0", "0"))
    before, _ = report(capsys, tmp_path, pairs)
    solved: dict[str, Pair] = {f"e{i}": ("1", "1") for i in range(8, 60)}
    after, _ = report(capsys, tmp_path, {**pairs, **solved})
    assert (after["place"], after["place_p"]) == (before["place"], before["place_p"])


def test_a_small_control_with_room_is_not_at_its_ceiling(capsys: Capture, tmp_path: Path) -> None:
    pairs = spread(lambda _: ("10", "5"), lambda _: ("10", "10"))
    for case in EASY[3:]:
        del pairs[case]
    target, controls = report(capsys, tmp_path, pairs, "usd")
    assert (target["gain"], target["place"]) == ("GAIN", "LOCALIZED")
    assert controls["control"] == "NO_CHANGE_SHOWN"


def test_a_solved_target_has_no_headroom(capsys: Capture, tmp_path: Path) -> None:
    pairs = spread(lambda index: ("0", "1") if index < 5 else ("1", "1"), lambda _: ("0", "0"))
    target, _ = report(capsys, tmp_path, pairs)
    assert (target["gain"], target["headroom"]) == ("NO_HEADROOM", 5)


def test_a_loss_is_never_localized(capsys: Capture, tmp_path: Path) -> None:
    pairs = spread(lambda _: ("1", "2"), lambda _: ("1", "4"))
    target, controls = report(capsys, tmp_path, pairs, "usd")
    assert (target["gain"], target["place"]) == ("LOSS", "NOT_SHOWN")
    assert controls["control"] == "MOVED"


def test_the_size_of_a_saving_localizes_it(capsys: Capture, tmp_path: Path) -> None:
    # Every case costs less, so the count of wins is equal in both strata.
    pairs = spread(lambda i: ("10", str(2 + i / 10)), lambda i: ("10", str(8 + i / 10)))
    target, _ = report(capsys, tmp_path, pairs, "usd")
    assert (target["gain"], target["place"]) == ("GAIN", "LOCALIZED")
    pairs = spread(lambda i: ("10", str(8 + i / 10)), lambda i: ("10", str(2 + i / 10)))
    target, _ = report(capsys, tmp_path, pairs, "usd")
    assert (target["gain"], target["place"]) == ("GAIN", "ELSEWHERE")


@pytest.mark.parametrize(
    ("old", "new", "outcome"),
    [
        ("h0\ttool\t1\t1\t1\n", "", "INCOMPLETE_RESULTS"),
        ("h0\ttool\t1", "h0\tsource\t1", "INVALID_RESULTS"),
        ("h0\ttool\t1", "h0\ttool\t2", "INVALID_RESULTS"),
        ("h0\ttool\t1", "other\ttool\t1", "INVALID_RESULTS"),
        ("h0\ttool\t1\t1\t1", "h0\ttool\t1\t2\t1", "INVALID_RESULTS"),
        ("h0\ttool\t1\t1\t1", "h0\ttool\t1\t1\t0", "INVALID_RESULTS"),
        ("h0\ttool\t1\t1\t1", "h0\ttool\t1\t1/2\t1", "INVALID_RESULTS"),
        ("h0\ttool\t1\t1\t1", "h0\ttool\t1\t1", "INVALID_RESULTS"),
        ("\tusd\n", "\tcost\n", "INVALID_RESULTS"),
    ],
)
def test_results_that_do_not_fit_the_design(
    capsys: Capture, tmp_path: Path, old: str, new: str, outcome: str
) -> None:
    path = write(tmp_path, design())
    _, ready = run(capsys, "check", path)
    content = table(spread(lambda _: ("0", "1"), lambda _: ("0", "0")), "exact")
    assert content.count(old) == 1
    results = tmp_path / "results.tsv"
    _ = results.write_text(content.replace(old, new), encoding="utf-8")
    code, found = run(capsys, "report", path, results, "--frozen", str(ready["digest"]))
    assert (code, found["type"]) == (2, outcome)


def promptfoo(pairs: Mapping[str, Pair]) -> list[Document]:
    return [
        {
            "testCase": {"metadata": {"caseId": case}},
            "prompt": {"label": arm},
            "failureReason": 1,
            "namedScores": {"exact": float(value), "usd": 0.00001, "answer": 0.5},
        }
        for case, values in pairs.items()
        for arm, value in zip(("source", "tool"), values, strict=True)
    ]


def test_a_promptfoo_report_gives_the_result_of_its_rows(capsys: Capture, tmp_path: Path) -> None:
    pairs = spread(lambda _: ("0", "1"), lambda _: ("0", "0"))
    _ = report(capsys, tmp_path, pairs)
    path = tmp_path / "design.json"
    digest = str(run(capsys, "check", path)[1]["digest"])
    tsv = run(capsys, "report", path, tmp_path / "results.tsv", "--frozen", digest)
    results = tmp_path / "latest.json"
    _ = results.write_text(json.dumps({"results": {"results": promptfoo(pairs)}}))
    code, found = run(capsys, "report", path, results, "--frozen", digest)
    assert (code, found["type"]) == (0, "REPORTED")
    assert found["targets"] == tsv[1]["targets"]


@pytest.mark.parametrize(
    ("member", "value", "detail"),
    [
        ("failureReason", 2, "provider error"),
        ("namedScores", {"exact": 1}, "no numeric named score 'usd'"),
        ("namedScores", {"exact": "1", "usd": 1}, "no numeric named score 'exact'"),
        ("testCase", {}, "testCase.metadata.caseId"),
        ("prompt", {"label": "other"}, "does not plan the run"),
        ("repeatIndex", 1, "does not plan the run"),
        ("repeatIndex", "0", "repeatIndex"),
    ],
)
def test_a_promptfoo_row_without_a_result_stops_the_report(
    capsys: Capture, tmp_path: Path, member: str, value: object, detail: str
) -> None:
    rows = promptfoo(spread(lambda _: ("0", "1"), lambda _: ("0", "0")))
    rows[3][member] = value
    path = write(tmp_path, design())
    results = tmp_path / "latest.json"
    _ = results.write_text(json.dumps({"results": {"results": rows}}))
    digest = str(run(capsys, "check", path)[1]["digest"])
    code, found = run(capsys, "report", path, results, "--frozen", digest)
    assert (code, found["type"]) == (2, "INVALID_RESULTS")
    assert detail in str(found["detail"])


def test_a_design_that_changed_after_the_freeze(capsys: Capture, tmp_path: Path) -> None:
    _, ready = check(capsys, tmp_path, design())
    path = write(tmp_path, put(design(), "contrasts.tool.predictions.easy", "UNKNOWN"))
    code, found = run(capsys, "report", path, "absent.tsv", "--frozen", str(ready["digest"]))
    assert (code, found["type"]) == (2, "DESIGN_CHANGED")


def test_repeats_do_not_add_cases(capsys: Capture, tmp_path: Path) -> None:
    path = write(tmp_path, put(design(), "repeats", 2))
    _, ready = run(capsys, "check", path)
    first = table(spread(lambda _: ("0", "1"), lambda _: ("0", "0")), "exact")
    again = "".join(
        line.replace("\t1\t", "\t2\t", 1) for line in first.splitlines(keepends=True)[1:]
    )
    results = tmp_path / "results.tsv"
    _ = results.write_text(first + again, encoding="utf-8")
    _, found = run(capsys, "report", path, results, "--frozen", str(ready["digest"]))
    target = cast("list[Document]", found["targets"])[0]
    assert (target["cases"], target["wins"]) == (8, 8)


def test_plan_reaches_its_power_and_one_case_less_does_not() -> None:
    win, loss, level = 0.4, 0.05, Fraction(1, 60)

    def power(cases: int) -> float:
        return sum(
            script.chance(cases, moved, win + loss) * script.chance(moved, wins, win / (win + loss))
            for moved in range(cases + 1)
            for wins in range(moved + 1)
            if 2 * wins > moved and script.sign_p(wins, moved - wins) <= level
        )

    cases, reached = script.cases_for(win, loss, level, 0.8)
    assert abs(reached - power(cases)) < 1e-9
    assert power(cases) >= 0.8 > power(cases - 1)


def test_plan_refuses_a_solved_stratum(capsys: Capture) -> None:
    rest = ("--repaired", "1", "--broken", "0", "--tests", "1")
    code, found = run(capsys, "plan", "--baseline-fails", "0/12", *rest)
    assert (code, found["type"]) == (1, "NOT_FEASIBLE")
    code, found = run(capsys, "plan", "--baseline-fails", "1", *rest)
    assert (code, found["cases"]) == (0, 6)
    code, found = run(capsys, "plan", "--baseline-fails", "1/0", *rest)
    assert (code, found["type"]) == (2, "INVALID_ARGUMENTS")


def test_the_command_runs_from_another_directory(tmp_path: Path) -> None:
    folder = tmp_path / "a folder; $HOME"
    folder.mkdir()
    path = write(folder, design())
    command = [sys.executable, str(SCRIPT), "check", str(path)]
    done = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, check=False)
    assert (done.returncode, json.loads(done.stdout)["type"], done.stderr) == (0, "READY", "")
