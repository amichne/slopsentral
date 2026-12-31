"""The gate rejects `typing.cast` under tools/, whatever name a file gives it."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from .gates import Stage, gate
from .sources import Sources

ROOT = Path(__file__).resolve().parents[2]
CONFIG = "tools/no-cast.toml"
SUBJECT = "tools/subject.py"


def check(root: Path, text: str) -> subprocess.CompletedProcess[str]:
    """Run the stage of the real gate on one file in an empty repository."""
    (root / "tools").mkdir()
    _ = shutil.copyfile(ROOT / CONFIG, root / CONFIG)
    _ = (root / SUBJECT).write_text(text, encoding="utf-8")
    sources = Sources(("source/not_read.py", SUBJECT))
    command = next(item for item in gate(sources) if item.stage is Stage.CASTS)
    # The gate starts Ruff with `uv run --locked`; this repository has no uv project.
    assert command.arguments[:2] == ("run", "--locked")
    return subprocess.run(
        [sys.executable, "-m", *command.arguments[2:]],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("text", "line"),
    [
        pytest.param('from typing import cast\nx = cast("int", 1)\n', 1, id="from-import"),
        pytest.param('from typing import cast as c\nx = c("int", 1)\n', 1, id="renamed-function"),
        pytest.param('import typing\nx = typing.cast("int", 1)\n', 2, id="module"),
        pytest.param('import typing as t\nx = t.cast("int", 1)\n', 2, id="renamed-module"),
        pytest.param(
            'def f() -> int:\n    from typing import cast\n    return cast("int", 1)\n',
            2,
            id="local-import",
        ),
        pytest.param("from typing_extensions import cast\n", 1, id="typing-extensions"),
        pytest.param(
            '# ruff: noqa\nimport typing\nx = typing.cast("int", 1)  # noqa: TID251\n',
            3,
            id="silenced",
        ),
    ],
)
def test_a_cast_is_rejected_with_its_line_and_the_alternative(
    tmp_path: Path, text: str, line: int
) -> None:
    checked = check(tmp_path, text)
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert f"{SUBJECT}:{line}:" in checked.stdout
    assert ".cast` is banned: a cast hides a changed type" in checked.stdout
    assert "Parse the value into an owned type" in checked.stdout


def test_a_star_import_cannot_hide_a_cast(tmp_path: Path) -> None:
    checked = check(tmp_path, 'from typing import *  # noqa: F403\nx = cast("int", 1)\n')
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert f"{SUBJECT}:1:" in checked.stdout
    assert "F403" in checked.stdout


def test_a_type_guard_and_another_cast_are_accepted(tmp_path: Path) -> None:
    checked = check(
        tmp_path,
        "from typing import TypeGuard\n\n\n"
        "def cast(value: object) -> TypeGuard[int]:\n"
        "    return isinstance(value, int)\n\n\n"
        "accepted = cast(1)\n",
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr
