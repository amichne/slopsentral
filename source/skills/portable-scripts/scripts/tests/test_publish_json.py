"""The atomic and self-checking guarantees, proved on the example script.

The interruption tests stop a real process with SIGKILL, which no handler can catch. They stop
it at a named call, so the result does not depend on timing.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

EXAMPLE = Path(__file__).resolve().parents[2] / "scripts/publish_json.py"
OLD = b'{"release": "old"}\n'
NEW = b'{\n  "release": "new"\n}\n'

# Runs the unchanged script with one fault. The arguments after `-c` are the fault, the script's
# directory, and the script's own arguments.
FAULTY_RUN = """
import os, resource, signal, sys
fault, directory, *arguments = sys.argv[1:]
sys.path.insert(0, directory)
import publish_json
def stop(*_):
    os.kill(os.getpid(), signal.SIGKILL)
if fault == "small-disk":
    resource.setrlimit(resource.RLIMIT_FSIZE, (8, 8))
elif fault == "other-writer":
    commit = os.replace
    def replace(staged, target):
        commit(staged, target)
        with open(target, "w") as output:
            output.write("other")
    os.replace = replace
else:
    setattr(os, fault, stop)
sys.exit(publish_json.main(arguments))
"""


def publish(*arguments: str | Path, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(EXAMPLE), *map(str, arguments)], cwd=cwd, capture_output=True, text=True, check=False
    )


def publish_with(fault: str, *arguments: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            FAULTY_RUN,
            fault,
            str(EXAMPLE.parent),
            *map(str, arguments),
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def outcome(result: subprocess.CompletedProcess[str]) -> tuple[str, int]:
    payload = cast("dict[str, str]", json.loads(result.stdout))
    return payload["type"], result.returncode


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "new input $(touch marker).json"
    _ = path.write_bytes(b'{"release":"new"}')
    return path


@pytest.fixture
def destination(tmp_path: Path) -> Path:
    directory = tmp_path / "published"
    directory.mkdir()
    path = directory / "release.json"
    _ = path.write_bytes(OLD)
    return path


@pytest.mark.parametrize("last_call", ["fsync", "replace"])
def test_an_interrupted_run_leaves_the_old_file(
    last_call: str, source: Path, destination: Path
) -> None:
    killed = publish_with(last_call, source, destination)
    assert killed.returncode == -9, killed.stderr
    assert destination.read_bytes() == OLD

    recovered = publish(source, destination, cwd=source.parent)
    assert outcome(recovered) == ("PUBLISHED", 0)
    assert destination.read_bytes() == NEW


def test_a_failed_write_leaves_the_old_file_and_no_staged_file(
    source: Path, destination: Path
) -> None:
    result = publish_with("small-disk", source, destination)
    assert outcome(result) == ("DESTINATION_UNWRITABLE", 5), result.stderr
    assert destination.read_bytes() == OLD
    assert list(destination.parent.iterdir()) == [destination]


def test_the_result_check_names_a_changed_result(source: Path, destination: Path) -> None:
    result = publish_with("other-writer", source, destination)
    assert outcome(result) == ("RESULT_MISMATCH", 6), result.stderr


def test_a_second_run_changes_nothing(source: Path, destination: Path) -> None:
    assert outcome(publish(source, destination, cwd=source.parent)) == ("PUBLISHED", 0)
    first = destination.stat()
    assert outcome(publish(source, destination, cwd=source.parent)) == ("UNCHANGED", 0)
    second = destination.stat()
    assert (second.st_ino, second.st_mtime_ns) == (first.st_ino, first.st_mtime_ns)
    assert list(destination.parent.iterdir()) == [destination]


def test_a_replacement_keeps_the_mode_and_the_link(source: Path, destination: Path) -> None:
    destination.chmod(0o640)
    link = source.parent / "current.json"
    link.symlink_to(destination)
    assert outcome(publish(source, link, cwd=source.parent)) == ("PUBLISHED", 0)
    assert link.is_symlink()
    assert destination.read_bytes() == NEW
    assert destination.stat().st_mode & 0o777 == 0o640


def test_it_runs_from_another_directory_with_literal_paths(
    source: Path, destination: Path, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    result = publish(
        os.path.relpath(source, elsewhere), os.path.relpath(destination, elsewhere), cwd=elsewhere
    )
    assert outcome(result) == ("PUBLISHED", 0), result.stderr
    assert not (elsewhere / "marker").exists()


def test_each_bad_input_has_a_name_and_an_exit_code_and_no_effect(
    source: Path, destination: Path
) -> None:
    directory = source.parent
    array = directory / "array.json"
    _ = array.write_bytes(b"[]")
    broken = directory / "broken.json"
    _ = broken.write_bytes(b"\xff")
    assert outcome(publish(source, cwd=directory)) == ("INVALID_ARGUMENTS", 2)
    assert outcome(publish("absent.json", destination, cwd=directory)) == ("SOURCE_UNREADABLE", 3)
    assert outcome(publish(array, destination, cwd=directory)) == ("SOURCE_INVALID", 4)
    assert outcome(publish(broken, destination, cwd=directory)) == ("SOURCE_INVALID", 4)
    absent = directory / "absent/release.json"
    assert outcome(publish(source, absent, cwd=directory)) == ("DESTINATION_UNWRITABLE", 5)
    assert destination.read_bytes() == OLD


@pytest.mark.parametrize("number", ["NaN", "-Infinity", "1e400", "9" * 5000])
def test_a_number_that_the_output_cannot_hold_is_an_invalid_source(
    number: str, source: Path, destination: Path
) -> None:
    _ = source.write_text(f'{{"amount": {number}}}')
    result = publish(source, destination, cwd=source.parent)
    assert result.stdout, result.stderr
    assert outcome(result) == ("SOURCE_INVALID", 4)
    assert destination.read_bytes() == OLD
