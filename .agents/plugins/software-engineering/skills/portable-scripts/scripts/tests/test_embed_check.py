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
SHIPPED = ("check_script.py", "embed_check.py", "lock_hosts.py", "publish_json.py")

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


def lock(script: Path) -> None:
    _ = subprocess.run(["uv", "lock", "--quiet", "--script", str(script)], check=True)


def interpreter(script: Path) -> str:
    return subprocess.run(
        ["uv", "python", "find", "--script", str(script)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def script(tmp_path: Path) -> Path:
    path = tmp_path / "count arguments.py"
    _ = path.write_text(PLAIN)
    path.chmod(0o755)
    lock(path)
    return path


@pytest.mark.parametrize("shipped", SHIPPED)
def test_each_shipped_script_passes_its_current_block(shipped: str) -> None:
    script = SKILL / "scripts" / shipped
    assert outcome(run(EMBED, "--verify", script)) == ("CURRENT", 0)
    assert outcome(run(script, "--check")) == ("CHECKED", 0)


def test_a_plain_script_gets_a_working_check(script: Path) -> None:
    script_lock = script.with_name(f"{script.name}.lock")
    locked = script_lock.read_bytes()
    assert outcome(run(EMBED, "--verify", script)) == ("OUTDATED", 1)
    assert script.read_text() == PLAIN
    assert outcome(run(EMBED, script)) == ("EMBEDDED", 0)
    assert outcome(run(script, "--check")) == ("CHECKED", 0)
    # The script still does its own work, and its other arguments are its own.
    assert run(script, "--check", "x").stdout == "2\n"
    assert script.stat().st_mode & 0o777 == 0o755

    files = {path: path.read_bytes() for path in script.parent.iterdir()}
    shared = {script.with_name(name) for name in ("check_script.py", "check_script.py.lock")}
    assert set(files) == {script, script_lock} | shared
    assert files[script_lock] == locked
    assert outcome(run(EMBED, script)) == ("CURRENT", 0)
    assert {path: path.read_bytes() for path in script.parent.iterdir()} == files


def test_a_command_without_an_extension_runs_its_tests(script: Path) -> None:
    command = script.rename(script.with_name("count-arguments"))
    lock(command)
    assert outcome(run(EMBED, command)) == ("EMBEDDED", 0)
    passed = run(command, "--check")
    assert outcome(passed) == ("CHECKED", 0), passed.stderr
    assert "1 passed" in passed.stderr
    _ = command.write_text(command.read_text().replace("== 2", "== 3"))
    failed = run(command, "--check")
    assert json.loads(failed.stdout) == {"type": "CHECK_FAILED", "stage": "tests"}
    assert "1 failed" in failed.stderr


def test_the_check_uses_the_packages_of_the_script(script: Path) -> None:
    """The check has no `truststore`, and it has a different version of `packaging`."""
    text = PLAIN.replace(
        "dependencies = []", 'dependencies = ["packaging==24.2", "truststore==0.10.4"]'
    )
    text = text.replace("import sys\n", "import sys\n\nimport packaging\nimport truststore\n")
    text = text.replace(
        "\n\nif __name__",
        "\n\ndef test_packages() -> None:\n"
        '    assert packaging.__version__ == "24.2"\n'
        '    assert truststore.SSLContext.__name__ == "SSLContext"\n'
        "\n\nif __name__",
    )
    _ = script.write_text(text)
    lock(script)
    assert outcome(run(EMBED, script)) == ("EMBEDDED", 0)
    passed = run(script, "--check")
    assert outcome(passed) == ("CHECKED", 0), passed.stderr
    assert "2 passed" in passed.stderr

    # `packaging.pylock` is only in the check's newer `packaging`; `iniconfig` is only in the check.
    good = script.read_text()
    for name in ("packaging.pylock", "iniconfig"):
        _ = script.write_text(good.replace("import truststore\n", f"import {name}\n", 1))
        failed = run(script.parent / "check_script.py", interpreter(script), script)
        assert json.loads(failed.stdout) == {"type": "CHECK_FAILED", "stage": "types"}
        assert f"Cannot find module `{name}`" in failed.stderr


def test_an_embedded_test_can_import_pytest(script: Path) -> None:
    text = PLAIN.replace(
        '    assert count(["a", "b"]) == 2\n',
        "    import pytest  # noqa: PLC0415 -- only the check has pytest\n\n"
        "    with pytest.raises(AssertionError):\n        assert count([]) == 1\n",
    )
    _ = script.write_text(text)
    assert outcome(run(EMBED, script)) == ("EMBEDDED", 0)
    passed = run(script, "--check")
    assert outcome(passed) == ("CHECKED", 0), passed.stderr


@pytest.mark.parametrize(
    "edited", ["count arguments.py", "check_script.py", "check_script.py.lock"]
)
def test_an_edited_file_is_found_and_restored(edited: str, script: Path) -> None:
    assert outcome(run(EMBED, script)) == ("EMBEDDED", 0)
    target = script.with_name(edited)
    good = target.read_text()
    old = {"count arguments.py": "raise SystemExit(3)", "check_script.py": '["ALL"]'}.get(
        edited, "sha256:"
    )
    weakened = good.replace(old, "")
    assert weakened != good
    _ = target.write_text(weakened)
    assert outcome(run(EMBED, "--verify", script)) == ("OUTDATED", 1)
    assert outcome(run(EMBED, script)) == ("EMBEDDED", 0)
    assert target.read_text() == good


def test_another_file_with_the_shared_name_is_kept(script: Path) -> None:
    other = script.with_name("check_script.py")
    _ = other.write_text("print('mine')\n")
    assert outcome(run(EMBED, script)) == ("CONFLICT", 5)
    assert other.read_text() == "print('mine')\n"
    assert script.read_text() == PLAIN


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("# /// script", "# script"),
        ('# requires-python = ">=3.12,<3.14"\n', ""),
        (">=3.12,<3.14", ">=3.10,<3.14"),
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
