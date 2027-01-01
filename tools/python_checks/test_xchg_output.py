"""The xchg projector writes only to a fresh path outside the source repository."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from xchg_ir import Harness
from xchg_project import Output, XchgError

from .decoded import table

if TYPE_CHECKING:
    from collections.abc import Iterator

ROOT = Path(__file__).resolve().parents[2]
# An xchg that creates the output directory it receives, so a path that passes leaves a trace.
WRITER = """
import pathlib, sys
pathlib.Path(sys.argv[sys.argv.index("--out") + 1]).mkdir()
print('{"findings": []}')
"""


@pytest.fixture
def home(tmp_path: Path) -> Path:
    home = tmp_path / "xchg"
    home.mkdir()
    _ = (home / "launch.py").write_text(WRITER)
    return home


@pytest.fixture
def inside() -> Iterator[Path]:
    """A new path in the repository, which a projector without the guard would create.

    It is beside the source graph, so a failed test does not change the graph that others read.
    """
    path = ROOT / f"projection-{uuid4().hex}"
    yield path
    shutil.rmtree(path, ignore_errors=True)


def _project(
    home: Path, out: str, *, source: str = str(ROOT), harness: str = "claude"
) -> subprocess.CompletedProcess[str]:
    """Run the command from the repository root, which relative paths start from."""
    options = ("--source", source, "--harness", harness, "--out", out)
    return subprocess.run(
        [sys.executable, str(ROOT / "tools/xchg_project.py"), *options],
        cwd=ROOT,
        env={**os.environ, "XCHG_HOME": str(home)},
        capture_output=True,
        text=True,
        check=False,
    )


def _refused(result: subprocess.CompletedProcess[str], outcome: str) -> None:
    assert (result.returncode, result.stdout) == (1, "")
    report = table(json.loads(result.stderr))
    assert report["type"] == "XCHG_FAILED"
    assert str(report["message"]).startswith(f"{outcome}: ")


@pytest.mark.parametrize("harness", Harness)
def test_an_output_inside_the_source_is_refused(harness: str, home: Path, inside: Path) -> None:
    result = _project(home, str(inside), harness=harness)
    assert not inside.exists()
    _refused(result, "OUTPUT_INSIDE_SOURCE")


def test_a_relative_output_inside_the_source_is_refused(home: Path, inside: Path) -> None:
    result = _project(home, str(inside.relative_to(ROOT)))
    assert not inside.exists()
    _refused(result, "OUTPUT_INSIDE_SOURCE")


def test_parent_segments_that_lead_into_the_source_are_refused(
    home: Path, inside: Path, tmp_path: Path
) -> None:
    result = _project(home, f"{tmp_path}/{os.path.relpath(inside, tmp_path)}")
    assert not inside.exists()
    _refused(result, "OUTPUT_INSIDE_SOURCE")


def test_a_link_that_leads_into_the_source_is_refused(
    home: Path, inside: Path, tmp_path: Path
) -> None:
    link = tmp_path / "link"
    link.symlink_to(inside.parent)
    result = _project(home, str(link / inside.name))
    assert not inside.exists()
    _refused(result, "OUTPUT_INSIDE_SOURCE")


@pytest.mark.parametrize("spelling", ["relative", "trailing-slash", "link"])
def test_no_spelling_of_the_source_defeats_the_guard(
    spelling: str, home: Path, inside: Path, tmp_path: Path
) -> None:
    link = tmp_path / "link"
    link.symlink_to(ROOT)
    source = {"relative": ".", "trailing-slash": f"{ROOT}/", "link": str(link)}[spelling]
    result = _project(home, str(inside), source=source)
    assert not inside.exists()
    _refused(result, "OUTPUT_INSIDE_SOURCE")


def test_a_linked_repository_is_the_directory_that_it_names(inside: Path, tmp_path: Path) -> None:
    """The command resolves its source first. Another caller can pass a link."""
    link = tmp_path / "link"
    link.symlink_to(ROOT)
    with pytest.raises(XchgError, match=r"^OUTPUT_INSIDE_SOURCE: "):
        _ = Output(link, inside)


def test_an_output_that_is_a_link_is_refused(home: Path, tmp_path: Path) -> None:
    """The link has no target yet, so a path that follows it looks free."""
    link, target = tmp_path / "link", tmp_path / "target"
    link.symlink_to(target)
    result = _project(home, str(link))
    assert not target.exists()
    _refused(result, "OUTPUT_EXISTS")


def test_a_directory_that_holds_the_source_is_refused(home: Path) -> None:
    _refused(_project(home, str(ROOT.parent)), "OUTPUT_EXISTS")


@pytest.mark.parametrize("parent", ["missing", "file", "loop"])
def test_an_output_without_a_parent_directory_is_refused(
    parent: str, home: Path, tmp_path: Path
) -> None:
    _ = (tmp_path / "file").write_text("")
    (tmp_path / "loop").symlink_to(tmp_path / "loop")
    _refused(_project(home, str(tmp_path / parent / "out")), "NOT_A_DIRECTORY")


def test_a_fresh_output_outside_the_source_is_written(home: Path, tmp_path: Path) -> None:
    """The nearest accepted path: it starts in the repository, and `..` leads out of it."""
    out = tmp_path / "out"
    result = _project(home, f"{ROOT}/source/{os.path.relpath(out, ROOT / 'source')}")
    assert (result.returncode, result.stderr) == (0, "")
    assert out.is_dir()


def test_a_name_that_only_starts_like_the_source_is_outside(home: Path, tmp_path: Path) -> None:
    """A source without a graph is rejected after the output passes."""
    source = tmp_path / "repository"
    source.mkdir()
    result = _project(home, f"{source}-out", source=str(source))
    _refused(result, "UNSAFE_PATH")
