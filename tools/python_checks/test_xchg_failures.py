"""Each expected failure of the xchg projector is one JSON outcome with exit status 1."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import xchg_project
from source_admission import Frozen
from xchg_ir import Harness
from xchg_project import Output, OverrideDirectory, Run, XchgError, checkout, project

from .decoded import table

if TYPE_CHECKING:
    from collections.abc import Callable

ROOT = Path(__file__).resolve().parents[2]
SILENT = """print('{"findings": []}')\n"""


def _run(source: Path, home: Path, out: Path) -> subprocess.CompletedProcess[str]:
    options = ("--source", str(source), "--harness", "claude", "--out", str(out))
    return subprocess.run(
        [sys.executable, str(ROOT / "tools/xchg_project.py"), *options],
        env={**os.environ, "XCHG_HOME": str(home)},
        capture_output=True,
        text=True,
        check=False,
    )


def _home(root: Path, launch: str = SILENT) -> Path:
    home = root / "xchg"
    home.mkdir()
    _ = (home / "launch.py").write_text(launch)
    return home


def _missing_source(root: Path) -> subprocess.CompletedProcess[str]:
    return _run(root / "missing", _home(root), root / "out")


def _file_as_source(root: Path) -> subprocess.CompletedProcess[str]:
    source = root / "file"
    _ = source.write_text("")
    return _run(source, _home(root), root / "out")


def _source_without_a_graph(root: Path) -> subprocess.CompletedProcess[str]:
    source = root / "repository"
    source.mkdir()
    return _run(source, _home(root), root / "out")


def _source_with_a_backslash_in_a_name(root: Path) -> subprocess.CompletedProcess[str]:
    source = root / "repository"
    (source / "source").mkdir(parents=True)
    _ = (source / "source/a\\b.txt").write_text("")
    return _run(source, _home(root), root / "out")


def _existing_output(root: Path) -> subprocess.CompletedProcess[str]:
    return _run(ROOT, _home(root), root)


def _output_name_that_is_too_long(root: Path) -> subprocess.CompletedProcess[str]:
    return _run(ROOT, _home(root), root / ("a" * 300))


def _override_that_is_a_loop(root: Path) -> subprocess.CompletedProcess[str]:
    loop = root / "loop"
    loop.symlink_to(loop)
    return _run(ROOT, loop, root / "out")


def _git_diagnostic_that_is_not_utf8(root: Path) -> subprocess.CompletedProcess[str]:
    home = _home(root)
    _ = (home / ".git").write_bytes(b"gitdir: /missing/\xff\n")
    return _run(ROOT, home, root / "out")


def _xchg_report_that_is_not_json(root: Path) -> subprocess.CompletedProcess[str]:
    return _run(ROOT, _home(root, "print('done')\n"), root / "out")


def _xchg_report_without_findings(root: Path) -> subprocess.CompletedProcess[str]:
    return _run(ROOT, _home(root, "print('{}')\n"), root / "out")


@pytest.mark.parametrize(
    ("attempt", "message"),
    [
        (_missing_source, "NOT_A_DIRECTORY: --source "),
        (_file_as_source, "NOT_A_DIRECTORY: --source "),
        (_source_without_a_graph, "UNSAFE_PATH: "),
        (_source_with_a_backslash_in_a_name, "SOURCE_REJECTED: ValueError("),
        (_existing_output, "OUTPUT_EXISTS: "),
        (_output_name_that_is_too_long, "[Errno "),
        (_override_that_is_a_loop, "NOT_A_DIRECTORY: XCHG_HOME "),
        (_git_diagnostic_that_is_not_utf8, "git rev-parse failed in "),
        (_xchg_report_that_is_not_json, "XCHG_REPORT_MALFORMED: "),
        (_xchg_report_without_findings, "XCHG_REPORT_MALFORMED: "),
    ],
)
def test_an_expected_failure_is_one_outcome(
    attempt: Callable[[Path], subprocess.CompletedProcess[str]], message: str, tmp_path: Path
) -> None:
    result = attempt(tmp_path)
    assert "Traceback" not in result.stderr
    outcome = table(json.loads(result.stderr))
    assert (result.returncode, result.stdout, outcome["type"]) == (1, "", "XCHG_FAILED")
    assert str(outcome["message"]).startswith(message)


def test_a_linked_source_directory_reaches_the_projection(tmp_path: Path) -> None:
    """The nearest accepted input of the rejected sources."""
    link = tmp_path / "link"
    link.symlink_to(ROOT)
    result = _run(link, _home(tmp_path), tmp_path / "out")
    assert (result.returncode, result.stderr) == (0, "")


def test_a_source_graph_without_a_field_is_a_named_failure(tmp_path: Path) -> None:
    frozen = Frozen({}, {}, {"name": "slopsentral"})
    run = Run(ROOT, frozen, tmp_path, OverrideDirectory(tmp_path), tmp_path)
    with pytest.raises(XchgError, match=r"^SOURCE_REJECTED: the source graph has no '"):
        _ = project(Harness.CLAUDE, run, Output(ROOT, tmp_path / "out"))


@pytest.mark.parametrize("text", ["", "[]", '{"commit": "a"}', '{"repository": 1, "commit": "a"}'])
def test_a_malformed_pin_is_a_named_failure(
    text: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pin = tmp_path / "xchg.json"
    _ = pin.write_text(text)
    monkeypatch.setattr(xchg_project, "PIN", pin)
    monkeypatch.delenv("XCHG_HOME", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    with pytest.raises(XchgError, match=r"^PIN_MALFORMED: "):
        _ = checkout()
