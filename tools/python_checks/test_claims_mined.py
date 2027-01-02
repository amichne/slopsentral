"""The tasks from history: each start fails, each repair passes, and no bad file stops the check.

A checkout without the commit of a task, such as a shallow one, skips that task by name.
"""

from __future__ import annotations

import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from tools.claims import mine, suite
from tools.claims.__main__ import prove_case
from tools.claims.mined import BUNDLES, CASES, ROOT, TASKS, VARIATIONS, MissingHistory, blob
from tools.claims.model import Arm, Case
from tools.claims.session import grade_tree

if TYPE_CHECKING:
    from pathlib import Path


def built(name: str) -> Case:
    try:
        return CASES[name]()
    except MissingHistory as error:
        pytest.skip(f"{name}: {error}")


# The start of `slow-reader` needs its whole time limit, and each request of seven tasks holds it.
# `python -m tools.claims.mine prove` proves those.
@pytest.mark.parametrize(
    "name", [name for name in CASES if name not in {"slow-reader", "seven-changes", *BUNDLES}]
)
def test_only_the_repaired_state_passes(name: str) -> None:
    assert prove_case(built(name)) == []


@pytest.mark.parametrize("name", ["new-host", "safe-replace", "damaged-tree", "copilot-answer"])
def test_a_malformed_file_fails_every_part(name: str) -> None:
    case = built(name)
    broken = dict.fromkeys(case.reference, "def broken(:\n")
    assert not any(grade_tree(case, case.start, broken).parts.values())


def test_only_an_absent_commit_is_missing_history() -> None:
    with pytest.raises(MissingHistory):
        _ = blob("0" * 40, "README.md")
    with pytest.raises(subprocess.CalledProcessError):
        _ = blob("HEAD", "no/such/file")


def test_a_missing_checkout_stops_before_a_paid_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("CLAIMS_XCHG", raising=False)
    given = ("--tasks", "new-host,row-order", "--out", str(tmp_path))
    assert mine.main(["run", *given]) == 2
    assert "MISSING_HISTORY: set CLAIMS_XCHG" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []
    assert mine.main(["prove", "--tasks", "row-order"]) == 1


def test_a_changed_probe_gives_a_new_identity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    case = built("new-host")
    _ = shutil.copytree(ROOT / "tools/claims/checks", tmp_path / "tools/claims/checks")
    monkeypatch.setattr(suite, "ROOT", tmp_path)
    earlier = suite.digest_of([case])
    for name in ("hosts.py", "package_fixture.py"):
        with (tmp_path / "tools/claims/checks/probes" / name).open("a") as file:
            _ = file.write("# changed\n")
        later = suite.digest_of([case])
        assert later != earlier
        earlier = later


def test_both_arms_are_the_same_because_only_a_baseline_runs() -> None:
    case = built("new-host")
    assert case.prompt(Arm.WITHOUT) == case.prompt(Arm.WITH)
    assert case.tree(Arm.WITHOUT) == case.tree(Arm.WITH)


def test_each_variation_changes_a_known_task() -> None:
    known = {*TASKS, *VARIATIONS, "the seven tasks that it holds"}
    assert all(one.of in known for one in VARIATIONS.values())
