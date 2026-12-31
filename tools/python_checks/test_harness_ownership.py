"""Exactly one projector publishes each harness, and the publication workflow runs that one."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml
from projection.materialize import TREES
from xchg_ir import HOSTS
from xchg_project import XCHG_HARNESSES

from .decoded import table, tables

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/publish-harnesses.yml"
NATIVE = "tools/project_marketplaces.py"
XCHG = "tools/xchg_project.py"
# Records its arguments in place of a projection.
STUB = """#!/bin/sh
printf '%s\\n' "$@" > "$CALLED"
"""


def publication() -> dict[str, object]:
    return table(table(table(yaml.safe_load(WORKFLOW.read_text()))["jobs"])["publish"])


def published() -> list[str]:
    """The harnesses in the publication matrix."""
    matrix = table(table(publication()["strategy"])["matrix"])
    return [str(entry["harness"]) for entry in tables(matrix["include"])]


def projection(harness: str) -> str:
    """The script of the projection step, with the harness that GitHub writes into it."""
    steps = [step for step in tables(publication()["steps"]) if step.get("id") == "projection"]
    assert len(steps) == 1
    return str(steps[0]["run"]).replace("${{ matrix.harness }}", harness)


def project(harness: str, tmp_path: Path) -> tuple[int, list[str]]:
    """Run the projection step with a recorded `python3`; return its status and that call."""
    stub = tmp_path / "bin/python3"
    stub.parent.mkdir()
    _ = stub.write_text(STUB)
    stub.chmod(0o755)
    called = tmp_path / "called"
    environment = {
        "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}",
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "CALLED": str(called),
    }
    # GitHub runs a step without a `shell` key through `bash -e`.
    result = subprocess.run(
        ["bash", "-e", "-c", projection(harness)], env=environment, capture_output=True, check=False
    )
    return result.returncode, called.read_text().splitlines() if called.is_file() else []


def test_every_harness_has_exactly_one_projector() -> None:
    assert sorted([*XCHG_HARNESSES, *TREES]) == sorted(HOSTS)


def test_the_shadow_baseline_names_the_native_harnesses() -> None:
    baseline = table(json.loads((ROOT / "tools/xchg-shadow.json").read_bytes()))
    assert baseline.keys() == TREES.keys()


@pytest.mark.parametrize("harness", published())
def test_the_workflow_publishes_through_the_projector_of_the_harness(
    harness: str, tmp_path: Path
) -> None:
    owner = {**dict.fromkeys(TREES, NATIVE), **dict.fromkeys(XCHG_HARNESSES, XCHG)}[harness]
    out = str(tmp_path / f"projected-{harness}")
    assert project(harness, tmp_path) == (
        0,
        [owner, "--source", ".", "--harness", harness, "--out", out],
    )


def test_the_workflow_rejects_a_harness_without_a_projector(tmp_path: Path) -> None:
    status, called = project("unknown", tmp_path)
    assert (status != 0, called) == (True, [])
