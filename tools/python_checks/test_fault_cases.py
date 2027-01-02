"""The gate for failures: each Python program declares how it reacts, or is in a list that only shrinks."""

import json
import shutil
from collections.abc import Mapping
from pathlib import Path

import fault_sweep
import finding_baseline
import pytest

from tools.python_checks import fault_coverage
from tools.python_checks.sources import Sources, discover

ROOT = Path(__file__).resolve().parents[2]
# pytest already runs one worker for each core, and the slowest sweeps end last.
JOBS = 2


@pytest.mark.parametrize("path", fault_coverage.case_files(ROOT), ids=lambda path: path.stem)
def test_each_failure_has_a_declared_outcome(path: Path) -> None:
    report = fault_sweep.sweep(fault_sweep.read_subject(path), ROOT, JOBS)
    shown = [f"{at.rule} {at.case}: {at.run}: {at.detail}" for at in report.findings]
    assert shown == []


def authored() -> tuple[str, ...]:
    sources = discover(ROOT)
    assert isinstance(sources, Sources)
    return sources.paths


def compare(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], coverage: Mapping[str, object], *since: str
) -> tuple[int, dict[str, object]]:
    report = tmp_path / "report.json"
    _ = report.write_text(json.dumps(coverage))
    baseline = str(ROOT / fault_coverage.UNSWEPT)
    status = finding_baseline.main(
        ["check", "--baseline", baseline, "--report", str(report), *since]
    )
    answer: dict[str, object] = json.loads(capsys.readouterr().out)
    return status, answer


def test_no_program_gains_an_effect_without_a_case(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Add a case file for a new program. When a program leaves the list, delete its row."""
    coverage = fault_coverage.examine(ROOT, authored()).report()
    status, answer = compare(tmp_path, capsys, coverage, "--since", "origin/main")
    assert (status, answer["type"]) == (0, "HELD"), json.dumps(answer, indent=2)


def test_a_new_program_without_a_case_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "repository"
    _ = shutil.copytree(ROOT / fault_coverage.CASES, root / fault_coverage.CASES)
    _ = (root / "new.py").write_text('from pathlib import Path\n\nPath("x").write_text("")\n')
    _ = (root / "test_new.py").write_text('open("x")\n')
    found = fault_coverage.examine(root, ["new.py", "test_new.py"])
    assert found == fault_coverage.Coverage(1, {"new.py": [3]})
    status, answer = compare(tmp_path, capsys, found.report())
    assert (status, answer["type"]) == (1, "VIOLATIONS")
