"""Exactly one projector publishes each harness, and the publication workflow runs that one."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import verify_marketplaces
import xchg_project
import yaml
from projection.materialize import TREES
from xchg_ir import HOSTS
from xchg_project import XCHG_HARNESSES, HarnessOwnerError, Projector, projector_of

from .decoded import table, tables

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/publish-harnesses.yml"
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
    assert {harness: projector_of(harness) for harness in HOSTS} == {
        **dict.fromkeys(TREES, Projector.NATIVE),
        **dict.fromkeys(XCHG_HARNESSES, Projector.XCHG),
    }


def test_a_harness_that_no_projector_lists_is_a_named_failure() -> None:
    with pytest.raises(HarnessOwnerError, match=r"^HARNESS_WITHOUT_PROJECTOR: unknown$"):
        _ = projector_of("unknown")


def test_a_harness_that_both_projectors_list_is_a_named_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(xchg_project, "XCHG_HARNESSES", ("codex",))
    with pytest.raises(HarnessOwnerError, match=r"^HARNESS_WITH_TWO_PROJECTORS: codex$"):
        _ = projector_of("codex")


@pytest.mark.parametrize(
    ("xchg", "native"),
    [
        pytest.param(XCHG_HARNESSES, tuple(TREES), id="current"),
        pytest.param(("claude", "codex"), ("github-copilot", "amp", "pi"), id="exchanged"),
    ],
)
def test_the_marketplace_verification_follows_the_projector_lists(
    xchg: tuple[str, ...],
    native: tuple[str, ...],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(xchg_project, "XCHG_HARNESSES", xchg)
    monkeypatch.setattr(xchg_project, "TREES", dict.fromkeys(native, "tree"))
    called = tmp_path / "called"
    for name, text in {
        "python3": """#!/bin/sh\necho "$5 $1" >> "$CALLED"\n""",
        "node": "#!/bin/sh\n",
    }.items():
        stub = tmp_path / name
        _ = stub.write_text(text)
        stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("CALLED", str(called))
    monkeypatch.setattr(sys, "argv", ["verify_marketplaces.py"])
    assert verify_marketplaces.main() == 0
    assert dict(line.split() for line in called.read_text().splitlines()) == {
        harness: "tools/xchg_project.py" if harness in xchg else "tools/project_marketplaces.py"
        for harness in ("codex", "github-copilot", "amp")
    }


def test_the_shadow_baseline_names_the_native_harnesses() -> None:
    baseline = table(json.loads((ROOT / "tools/xchg-shadow.json").read_bytes()))
    assert baseline.keys() == TREES.keys()


@pytest.mark.parametrize("harness", published())
def test_the_workflow_publishes_through_the_projector_of_the_harness(
    harness: str, tmp_path: Path
) -> None:
    out = str(tmp_path / f"projected-{harness}")
    assert project(harness, tmp_path) == (
        0,
        [projector_of(harness), "--source", ".", "--harness", harness, "--out", out],
    )


def test_the_workflow_rejects_a_harness_without_a_projector(tmp_path: Path) -> None:
    status, called = project("unknown", tmp_path)
    assert (status != 0, called) == (True, [])
