"""A projection reads one whole state of the source, and the lock states that state."""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

import project_marketplaces as admission
import pytest
from project_marketplaces import Failure, ProjectionError, capture, commit_time, freeze

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

SOURCE = "source/skills/s/SKILL.md"
EVIDENCE = "docs/evidence.txt"
IDENTITY = ("-c", "user.name=Test", "-c", "user.email=test@example.org")


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    root = tmp_path / "repository"
    for name in (SOURCE, EVIDENCE):
        path = root / name
        path.parent.mkdir(parents=True)
        _ = path.write_text("authored\n")
        path.chmod(0o644)
    for command in (("init", "-q"), (*IDENTITY, "commit", "--allow-empty", "-qm", "source")):
        _ = subprocess.run(("git", *command), cwd=root, check=True)
    return root


def _nothing(_path: Path) -> None:
    return None


def _bytes(path: Path) -> None:
    _ = path.write_text("changed\n")


def _mode(path: Path) -> None:
    path.chmod(0o600)


def _removal(path: Path) -> None:
    path.unlink()


def _resolve_after(
    monkeypatch: pytest.MonkeyPatch, change: Callable[[Path], None], name: str
) -> None:
    """Change one file of the repository after the snapshot, while the graph is resolved."""

    def graph(operation: str, _frozen: Path, repository: Path) -> object:
        if operation == "evidence":
            return [EVIDENCE]
        change(repository / name)
        return {"name": "kit", "plugins": list[object]()}

    monkeypatch.setattr(admission, "graph", graph)


@pytest.mark.parametrize("name", [SOURCE, EVIDENCE])
@pytest.mark.parametrize("change", [_bytes, _mode, _removal])
def test_a_source_that_changes_while_it_is_read_is_refused(
    change: Callable[[Path], None],
    name: str,
    repository: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _resolve_after(monkeypatch, change, name)
    with pytest.raises(ProjectionError) as refused:
        _ = freeze(repository, tmp_path / "workspace")
    assert refused.value.failure is Failure.INPUT_CHANGED


def test_a_source_that_does_not_change_is_admitted(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The nearest accepted input. A change after this cannot reach the workspace."""
    _resolve_after(monkeypatch, _nothing, SOURCE)
    frozen = freeze(repository, tmp_path / "workspace")
    _bytes(repository / SOURCE)
    assert (frozen.files.keys(), frozen.evidence.keys()) == ({SOURCE}, {EVIDENCE})
    assert (tmp_path / "workspace" / SOURCE).read_text() == "authored\n"


def test_evidence_that_leads_out_of_the_repository_is_refused(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "outside.txt"
    _ = outside.write_text("private\n")
    (repository / EVIDENCE).unlink()
    (repository / EVIDENCE).symlink_to(outside)
    _resolve_after(monkeypatch, _nothing, SOURCE)
    with pytest.raises(ProjectionError, match="escaped") as refused:
        _ = freeze(repository, tmp_path / "workspace")
    assert refused.value.failure is Failure.SOURCE_REJECTED


def test_a_child_that_prints_too_much_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    script = "import sys\nsys.stderr.write('a' * 200_000)\n"
    monkeypatch.setattr(admission, "MAX_OUTPUT", 200_000)
    assert len(capture([sys.executable, "-c", script], 60).stderr) == 200_000
    monkeypatch.setattr(admission, "MAX_OUTPUT", 199_999)
    with pytest.raises(subprocess.SubprocessError):
        _ = capture([sys.executable, "-c", script], 60)


def test_a_child_that_never_ends_is_stopped() -> None:
    with pytest.raises(subprocess.TimeoutExpired):
        _ = capture([sys.executable, "-c", "import time\ntime.sleep(600)\n"], 1)


@pytest.mark.parametrize(
    ("stamp", "expected"),
    [
        # `%cI` on current git; older git printed `+00:00` for this commit.
        ("1765464268 +0000\n", "2025-12-11T14:44:28Z"),
        ("1765464268 -0500\n", "2025-12-11T09:44:28-05:00"),
        ("1765464268 +0530\n", "2025-12-11T20:14:28+05:30"),
    ],
)
def test_commit_time_matches_strict_iso_with_z_for_utc(stamp: str, expected: str) -> None:
    """The lock's `generatedAt` must not depend on the git version that projects it."""
    assert commit_time(stamp) == expected


def test_commit_time_rejects_unexpected_output() -> None:
    with pytest.raises(ValueError, match="2025-12-11"):
        _ = commit_time("2025-12-11T14:44:28+00:00")
