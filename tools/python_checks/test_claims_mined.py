"""The tasks from history: each start fails, each repair passes, and no bad file stops the check.

A checkout without the commit of a task, such as a shallow one, skips that task by name.
"""

from __future__ import annotations

import pytest

from tools.claims.__main__ import prove_case
from tools.claims.mined import BUNDLES, CASES, TASKS, VARIATIONS, MissingHistory
from tools.claims.model import Arm, Case
from tools.claims.session import grade_tree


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


def test_both_arms_are_the_same_because_only_a_baseline_runs() -> None:
    case = built("new-host")
    assert case.prompt(Arm.WITHOUT) == case.prompt(Arm.WITH)
    assert case.tree(Arm.WITHOUT) == case.tree(Arm.WITH)


def test_each_variation_changes_a_known_task() -> None:
    known = {*TASKS, *VARIATIONS, "the seven tasks that it holds"}
    assert all(one.of in known for one in VARIATIONS.values())
