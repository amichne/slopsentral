"""The embedded `--check` accepts the shipped file and rejects each defect added to a copy."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

EXAMPLE = Path(__file__).resolve().parents[2] / "assets/publish_json.py"
ENTRY = "\n\n# >>> self-check"

# Each defect names the stage that must reject it and a text that the stage must report.
DEFECTS = {
    "wrong type": ('def size() -> int:\n    return "x"\n', "types", "[bad-return]"),
    "suppression": (
        'def size() -> int:\n    return "x"  # type: ignore\n',
        "types",
        "[bad-return]",
    ),
    "unannotated parameter": (
        "def same(value) -> None:\n    print(value)\n",
        "types",
        "[implicit-any-parameter]",
    ),
    "unannotated return": ("def same():\n    return 1\n", "types", "[unannotated-return]"),
    "missing case": (
        "def rank(outcome: Published | Unchanged) -> None:\n"
        "    match outcome:\n        case Published():\n            print(1)\n",
        "types",
        "Missing cases: Unchanged",
    ),
    "lint": ("def show() -> None:\n    eval('1')\n", "lint", "S307"),
    "format": ("def show() -> None:\n    print( 1 )\n", "format", "Would reformat"),
    "failing test": (
        "def test_defect() -> None:\n    assert len(USAGE) == 0\n",
        "tests",
        "test_defect",
    ),
}


# A project's own pytest hook, which skips every test that pytest collects.
SKIP_ALL = """
import pytest


def pytest_collection_modifyitems(items):
    for item in items:
        item.add_marker(pytest.mark.skip)
"""


def check(script: Path, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(script), "--check"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTEST_ADDOPTS": "--collect-only"},
    )


def test_the_shipped_example_passes_its_own_check(tmp_path: Path) -> None:
    result = check(EXAMPLE, tmp_path)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"type": "CHECKED"}
    assert "type coverage 100.00%" in result.stderr


@pytest.mark.parametrize("name", DEFECTS)
def test_the_check_rejects(name: str, tmp_path: Path) -> None:
    code, stage, report = DEFECTS[name]
    script = tmp_path / EXAMPLE.name
    _ = shutil.copy2(EXAMPLE, script)
    _ = shutil.copy2(f"{EXAMPLE}.lock", f"{script}.lock")
    # A permissive configuration beside the script must not weaken its check.
    _ = (tmp_path / "pyrefly.toml").write_text('preset = "off"\n')
    _ = (tmp_path / "ruff.toml").write_text('exclude = ["*"]\n')
    _ = (tmp_path / "conftest.py").write_text(SKIP_ALL)
    text = script.read_text()
    assert text.count(ENTRY) == 1
    _ = script.write_text(text.replace(ENTRY, f"\n\n{code}{ENTRY}"))
    result = check(script, tmp_path)
    assert result.returncode == 1, result.stderr
    assert json.loads(result.stdout) == {"type": "CHECK_FAILED", "stage": stage}
    assert report in result.stderr
