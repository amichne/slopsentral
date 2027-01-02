"""Check each verdict against its nearest neighbor, and each refusal of a plan."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

from experiment_plan import (  # noqa: E402 - the script directory is not an installed package.
    is_array,
    is_object,
    main,
    read_plan,
)

EXAMPLE = SCRIPTS.parent / "assets/plan.json"


def answer(capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, dict[str, object]]:
    code = main(arguments)
    found: object = json.loads(capsys.readouterr().out)
    assert is_object(found)
    return code, found


@pytest.mark.parametrize(
    ("saving", "missed", "expected"),
    [
        (25, 0, "SUPPORTED"),
        (24.9, 0, "INCONCLUSIVE"),
        (10.1, 0, "INCONCLUSIVE"),
        (10, 0, "REFUTED"),
        (25, 1, "GUARD_BROKEN"),
        (10, 1, "REFUTED"),
        (25, None, "NOT_MEASURED"),
    ],
)
def test_verdict(
    saving: float,
    missed: int | None,
    expected: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gain, guard = tmp_path / "gain.json", tmp_path / "guard.json"
    _ = gain.write_text(json.dumps({"checks.median_saving_percent": saving}))
    _ = guard.write_text(json.dumps({} if missed is None else {"checks.missed_failures": missed}))
    digest = read_plan(EXAMPLE.read_text()).digest
    code, found = answer(capsys, "judge", str(EXAMPLE), str(gain), str(guard), "--frozen", digest)
    verdicts = found["verdicts"]
    assert code == 0
    assert is_array(verdicts)
    assert is_object(verdicts[0])
    assert verdicts[0]["verdict"] == expected


def test_a_changed_limit_is_not_the_frozen_plan(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    changed, results = tmp_path / "plan.json", tmp_path / "results.json"
    _ = changed.write_text(EXAMPLE.read_text().replace('"success": 25', '"success": 20'))
    _ = results.write_text("{}")
    code, found = answer(
        capsys,
        "judge",
        str(changed),
        str(results),
        "--frozen",
        read_plan(EXAMPLE.read_text()).digest,
    )
    assert (code, found["type"]) == (2, "PLAN_CHANGED")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('"success": 25', '"success": 10'),
        ('"success": 25', '"success": true'),
        ('"intent": "', '"intent": "", "aim": "'),
        ('"better": "higher"', '"better": "more"'),
        ('"schemaVersion": 1', '"schemaVersion": 2'),
    ],
)
def test_a_plan_without_a_usable_limit_is_refused(
    old: str, new: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    plan = tmp_path / "plan.json"
    _ = plan.write_text(EXAMPLE.read_text().replace(old, new, 1))
    code, found = answer(capsys, "check", str(plan))
    assert (code, found["type"]) == (2, "INVALID_PLAN")


def test_a_metric_in_two_result_files_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    results = tmp_path / "results.json"
    _ = results.write_text('{"checks.missed_failures": 0}')
    digest = read_plan(EXAMPLE.read_text()).digest
    code, found = answer(
        capsys, "judge", str(EXAMPLE), str(results), str(results), "--frozen", digest
    )
    assert (code, found["type"]) == (2, "INVALID_RESULTS")
