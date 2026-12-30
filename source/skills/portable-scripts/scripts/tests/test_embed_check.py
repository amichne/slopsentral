"""`embed_check.py` gives an ordinary script a working `--check` and never half a change."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import cast

import pytest

SKILL = Path(__file__).resolve().parents[2]
EMBED = SKILL / "scripts/embed_check.py"
EXAMPLE = SKILL / "assets/publish_json.py"

PLAIN = '''\
#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = []
# [tool.uv]
# no-build = true
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Print the number of arguments."""

import sys


def count(arguments: list[str]) -> int:
    return len(arguments)


def test_count() -> None:
    assert count(["a", "b"]) == 2


if __name__ == "__main__":
    print(count(sys.argv[1:]))
'''


def run(command: Path, *arguments: str | Path, **settings: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(command), *map(str, arguments)],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, **settings},
    )


def outcome(result: subprocess.CompletedProcess[str]) -> tuple[str, int]:
    assert result.stdout, result.stderr
    return cast("dict[str, str]", json.loads(result.stdout))["type"], result.returncode


@pytest.fixture
def script(tmp_path: Path) -> Path:
    path = tmp_path / "count arguments.py"
    _ = path.write_text(PLAIN)
    path.chmod(0o755)
    return path


def test_the_shipped_example_holds_the_current_block() -> None:
    assert outcome(run(EMBED, "--verify", EXAMPLE)) == ("CURRENT", 0)


def test_a_plain_script_gets_a_working_check(script: Path) -> None:
    assert outcome(run(EMBED, "--verify", script)) == ("OUTDATED", 1)
    assert script.read_text() == PLAIN
    assert outcome(run(EMBED, script)) == ("EMBEDDED", 0)
    assert outcome(run(script, "--check")) == ("CHECKED", 0)
    # The script still does its own work, and its other arguments are its own.
    assert run(script, "--check", "x").stdout == "2\n"
    assert script.stat().st_mode & 0o777 == 0o755

    files = {path: path.read_bytes() for path in script.parent.iterdir()}
    assert set(files) == {script, script.with_name(f"{script.name}.lock")}
    assert outcome(run(EMBED, script)) == ("CURRENT", 0)
    assert {path: path.read_bytes() for path in script.parent.iterdir()} == files


def test_an_edited_block_is_found_and_restored(script: Path) -> None:
    assert outcome(run(EMBED, script)) == ("EMBEDDED", 0)
    good = script.read_text()
    weakened = good.replace('select = ["ALL"]', "select = []")
    assert weakened != good
    _ = script.write_text(weakened)
    assert outcome(run(EMBED, "--verify", script)) == ("OUTDATED", 1)
    assert outcome(run(EMBED, script)) == ("EMBEDDED", 0)
    assert script.read_text() == good


def test_a_failed_lock_changes_nothing(script: Path, tmp_path: Path) -> None:
    result = run(EMBED, script, UV_OFFLINE="1", UV_CACHE_DIR=str(tmp_path.parent / "empty-cache"))
    assert outcome(result) == ("LOCK_FAILED", 6), result.stderr
    assert script.read_text() == PLAIN
    assert list(tmp_path.iterdir()) == [script]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("# /// script", "# script"),
        ('# requires-python = ">=3.12,<3.14"\n', ""),
        ('if __name__ == "__main__":', "if True:"),
    ],
)
def test_an_unsupported_script_is_named_and_kept(old: str, new: str, script: Path) -> None:
    text = PLAIN.replace(old, new)
    _ = script.write_text(text)
    assert outcome(run(EMBED, script)) == ("UNSUPPORTED", 4)
    assert script.read_text() == text


def test_bad_arguments_have_their_own_names(tmp_path: Path) -> None:
    assert outcome(run(EMBED)) == ("INVALID_ARGUMENTS", 2)
    assert outcome(run(EMBED, "--unknown")) == ("INVALID_ARGUMENTS", 2)
    assert outcome(run(EMBED, tmp_path / "absent.py")) == ("UNREADABLE", 3)
