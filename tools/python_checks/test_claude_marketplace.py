"""The Claude marketplace on the default branch comes from the pinned xchg.

`MARKETPLACE` holds the values that Claude reads when a person adds the repository without a
branch. The bytes come from xchg alone. The artifact proof in `tools/generated.py` compares each
committed file with a new one, so no test here repeats that comparison.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

import claude_marketplace
import pytest
import xchg_project
from claude_marketplace import (
    BUNDLES,
    Absent,
    Outcome,
    Place,
    Present,
    Written,
    WrittenBesidePrevious,
    main,
    project_catalog,
    recover,
    write,
)
from source_admission import File, Frozen
from xchg_ir import Harness, JsonObject
from xchg_project import Output, Run, XchgError

from tools.generated import Artifact, GitFailed, generator, read_inventory
from tools.publish import Destination

from .decoded import table, tables

if TYPE_CHECKING:
    from collections.abc import Callable

ROOT = Path(__file__).resolve().parents[2]
TREE = ".claude-plugin"
STAGED = ".claude-plugin.staged"
PREVIOUS = ".claude-plugin.previous"
# Python announces each of these steps to an audit hook before the step occurs. It announces no
# write to an open file, no close and no `stat`.
STEPS = frozenset(
    {
        *("open", "os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.scandir"),
        *("os.chmod", "os.utime", "shutil.copytree", "shutil.rmtree"),
    }
)
DESCRIPTIONS = {
    "software-engineering": "Design proof-preserving boundaries and implement, verify, and "
    "deliver software with locked, atomic, self-checking scripts.",
    "kotlin-engineering": "Design, verify, review, and optimize Kotlin and Gradle changes.",
    "intellij-plugin-development": "Build, test, package, and diagnose IntelliJ Platform plugins.",
    "repository-knowledge": "Write technical documentation with source-backed glossaries and "
    "keep repository facts attributed to their evidence with a claim ledger.",
    "developer-tooling": "Author typed Python tools, schemas, Pkl contracts, and agent "
    "resources. Install language servers and ast-grep or change requested personal configuration.",
}
CATEGORIES = {
    "software-engineering": "Engineering",
    "kotlin-engineering": "Coding",
    "intellij-plugin-development": "Engineering",
    "repository-knowledge": "Productivity",
    "developer-tooling": "Productivity",
}
MARKETPLACE: dict[str, object] = {
    "name": "slopsentral",
    "owner": {"name": "Amichne"},
    "metadata": {
        "description": "Kotlin-first engineering with proof-preserving design, focused tests, and "
        "locked uv Python automation."
    },
    "plugins": [
        {
            "name": name,
            "description": description,
            "source": {
                "source": "git-subdir",
                "url": "https://github.com/amichne/slopsentral.git",
                "path": f"plugins/{name}",
                "ref": "harness/claude",
            },
            "category": CATEGORIES[name],
        }
        for name, description in DESCRIPTIONS.items()
    ],
}


def files(tree: Path) -> dict[str, bytes]:
    return {
        path.relative_to(tree).as_posix(): path.read_bytes()
        for path in tree.rglob("*")
        if path.is_file()
    }


def model(*names: str) -> dict[str, object]:
    return {
        "name": "market",
        "owner": {"name": "Owner", "email": "owner@example.org"},
        "description": "Market.",
        "sourceSha": "0" * 40,
        "generatedAt": "2026-11-30T00:00:00Z",
        "plugins": [
            {
                "name": name,
                "version": "1.2.3",
                "description": f"The {name} kit.",
                "homepage": "https://example.org/kit",
                "presentation": {"category": "Coding", "brandColor": "#2563EB"},
                "tags": list[str](),
                "references": [{"type": "SKILL", "name": "s", "sourcePath": "source/skills/s"}],
            }
            for name in names
        ],
    }


SKILL = {
    "source/skills/s/SKILL.md": b"---\nname: s\ndescription: Example\n---\n",
    "source/skills/s/skill.json": json.dumps(
        {
            "type": "SKILL_FACTS",
            "schemaVersion": 1,
            "invocation": "IMPLICIT",
            "governs": list[object](),
        }
    ).encode(),
}


@pytest.fixture
def run(tmp_path: Path) -> Run:
    workspace = tmp_path / "workspace"
    sources = {name: File(data, 0o644) for name, data in SKILL.items()}
    for name, file in sources.items():
        file.write(workspace / name)
    frozen = Frozen(sources, model("one", "two"))
    return Run(ROOT, frozen, workspace, xchg_project.checkout(), tmp_path)


class StepError(OSError):
    """The failure that a test puts into one step."""


class KilledError(BaseException):
    """The end of a process at one step: no handler of the command catches it."""


@dataclass
class Steps:
    """An audit hook: it records what `repository` holds before each step, and stops one step.

    Python cannot remove an audit hook, so `active` stops it after the test.
    """

    repository: Path
    stop: StepError | KilledError
    stop_at: int
    thread: int = field(default_factory=threading.get_ident)
    active: bool = False
    seen: list[dict[str, dict[str, bytes]]] = field(default_factory=list)

    def __call__(self, event: str, _: tuple[object, ...]) -> None:
        if not self.active or event not in STEPS or threading.get_ident() != self.thread:
            return
        self.active = False
        self.seen.append(trees(self.repository))
        self.active = True
        if len(self.seen) == self.stop_at:
            raise self.stop

    @property
    def stopped(self) -> bool:
        return len(self.seen) >= self.stop_at


def trees(repository: Path) -> dict[str, dict[str, bytes]]:
    """The files of each marketplace directory in `repository`: in use, staged or previous."""
    return {path.name: files(path) for path in repository.glob(f"{TREE}*")}


def earlier(repository: Path) -> dict[str, bytes]:
    """Put an earlier marketplace in `repository`, and return its files."""
    target = repository / TREE
    target.mkdir(parents=True)
    _ = (target / "marketplace.json").write_text("earlier")
    _ = (target / "earlier.json").write_text("{}")
    return files(target)


def test_the_committed_marketplace_holds_these_values() -> None:
    assert json.loads((ROOT / TREE / "marketplace.json").read_bytes()) == MARKETPLACE


def test_the_catalog_command_writes_no_host_file(tmp_path: Path) -> None:
    _ = shutil.copytree(ROOT / "source", tmp_path / "source")
    _ = subprocess.run(
        ["node", str(ROOT / "tools/catalog.mjs"), "--write", "--repo", str(tmp_path)], check=True
    )
    assert [path.name for path in tmp_path.iterdir()] == ["source"]


def test_the_xchg_artifact_has_the_whole_directory() -> None:
    found = read_inventory(ROOT, frozenset(artifact.value for artifact in Artifact))
    assert not isinstance(found, GitFailed), found
    assert found.outputs[Artifact.CLAUDE_MARKETPLACE.value] == {
        f"{TREE}/marketplace.json",
        f"{TREE}/xchg-lock.json",
    }
    (command,) = generator(Artifact.CLAUDE_MARKETPLACE).write
    assert command[-1] == "tools/claude_marketplace.py"


def test_xchg_writes_each_file_of_the_directory(run: Run, tmp_path: Path) -> None:
    target = tmp_path / "repository" / TREE
    target.mkdir(parents=True)
    _ = (target / "earlier.json").write_text("{}")
    assert write(run, recover(target)) == Written()
    out = tmp_path / "out"
    _ = project_catalog(run, Output(ROOT, out))
    assert files(target) == files(out / TREE)
    assert files(target).keys() == {"marketplace.json", "xchg-lock.json"}
    found = table(json.loads((target / "marketplace.json").read_bytes()))
    assert [(p["name"], p["description"]) for p in tables(found["plugins"])] == [
        ("one", "The one kit."),
        ("two", "The two kit."),
    ]
    assert found["owner"] == {"name": "Owner", "email": "owner@example.org"}
    assert "provenance" not in json.loads((target / "xchg-lock.json").read_bytes())


def test_each_entry_names_the_bundle_that_the_projection_writes(run: Run, tmp_path: Path) -> None:
    bundles, catalog = Output(ROOT, tmp_path / "bundles"), Output(ROOT, tmp_path / "catalog")
    found_in_bundles = xchg_project.project(Harness.CLAUDE, run, bundles)
    assert project_catalog(run, catalog) == found_in_bundles
    found = table(json.loads((catalog.path / TREE / "marketplace.json").read_bytes()))
    for plugin in tables(found["plugins"]):
        place = bundles.path / str(table(plugin["source"])["path"])
        manifest = table(json.loads((place / ".claude-plugin/plugin.json").read_bytes()))
        assert manifest["name"] == plugin["name"]


def test_a_failed_copy_keeps_the_earlier_directory(
    run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unreadable(
        harness: Harness, document: JsonObject, run: Run, out: Output, *options: str
    ) -> list[object]:
        found = xchg_project.project_document(harness, document, run, out, *options)
        (out.path / TREE / "unreadable.json").symlink_to("absent")
        return found

    monkeypatch.setattr(claude_marketplace, "project_document", unreadable)
    repository = tmp_path / "repository"
    before = earlier(repository)
    with pytest.raises(shutil.Error, match=r"unreadable\.json"):
        _ = write(run, recover(repository / TREE))
    assert trees(repository) == {TREE: before}


def test_a_failed_second_rename_returns_the_earlier_directory(
    run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = tmp_path / "repository"
    before = earlier(repository)
    failure = StepError()
    rename = Path.rename
    found: list[dict[str, dict[str, bytes]]] = []

    def fail_from_stage(path: Path, target: Path) -> Path:
        if path.name == STAGED:
            found.append(trees(repository))
            raise failure
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", fail_from_stage)
    with pytest.raises(StepError) as raised:
        _ = write(run, recover(repository / TREE))
    assert raised.value is failure
    assert [sorted(names) for names in found] == [[PREVIOUS, STAGED]]
    assert trees(repository) == {TREE: before}


@dataclass(frozen=True)
class Attempt:
    """One write that stops at step `stop_at`, and the directories before and after it."""

    steps: Steps
    before: dict[str, bytes]
    left: dict[str, dict[str, bytes]]
    outcome: Outcome | OSError | KilledError


@pytest.fixture
def attempts(run: Run, tmp_path: Path) -> Callable[[type[StepError | KilledError]], list[Attempt]]:
    """Write once for each step, and stop each write at its own step. The last write completes."""

    def attempt(stop: StepError | KilledError, stop_at: int) -> Attempt:
        repository = tmp_path / str(stop_at)
        before = earlier(repository)
        steps = Steps(repository, stop, stop_at)
        sys.addaudithook(steps)
        outcome: Outcome | OSError | KilledError
        steps.active = True
        try:
            place = recover(repository / TREE)
            outcome = write(replace(run, scratch=repository), place)
        except (OSError, KilledError) as error:
            outcome = error
        finally:
            steps.active = False
        return Attempt(steps, before, trees(repository), outcome)

    def every(stop: type[StepError | KilledError]) -> list[Attempt]:
        found = [attempt(stop(), 1)]
        while found[-1].steps.stopped:
            found.append(attempt(stop(), len(found) + 1))
        return found

    return every


def test_a_failed_step_leaves_a_whole_directory(
    attempts: Callable[[type[StepError | KilledError]], list[Attempt]],
) -> None:
    *failed, complete = attempts(StepError)
    assert failed
    assert complete.outcome == Written()
    assert complete.left.keys() == {TREE}
    new = complete.left[TREE]
    for attempt in failed:
        match attempt.outcome:
            case WrittenBesidePrevious(previous, reason):
                assert reason is attempt.steps.stop
                assert attempt.left.keys() == {TREE, previous.name}
                assert attempt.left[TREE] == new
            case OSError() as error:
                # `copytree` puts the failures of a copy into its own `shutil.Error`.
                assert error is attempt.steps.stop or isinstance(error, shutil.Error)
                assert attempt.left == {TREE: attempt.before}
            case Written() | KilledError():
                pytest.fail(f"step {attempt.steps.stop_at} failed without a report")


def test_the_run_after_a_killed_one_writes_the_whole_directory(
    attempts: Callable[[type[StepError | KilledError]], list[Attempt]], run: Run
) -> None:
    *killed, complete = attempts(KilledError)
    new = complete.left[TREE]
    absent = 0
    for attempt in killed:
        assert attempt.outcome is attempt.steps.stop
        if TREE in attempt.left:
            assert attempt.left[TREE] in (attempt.before, new)
        else:
            absent += 1
            assert attempt.left[PREVIOUS] == attempt.before
        repository = attempt.steps.repository
        place = recover(repository / TREE)
        assert trees(repository) in ({TREE: attempt.before}, {TREE: new})
        scratch = repository / "next"
        scratch.mkdir()
        assert write(replace(run, scratch=scratch), place) == Written()
        assert trees(repository) == {TREE: new}
    assert absent == 1


@pytest.mark.parametrize(
    ("found", "place", "kept"),
    [
        ((), Absent, None),
        ((TREE,), Present, TREE),
        ((PREVIOUS,), Present, PREVIOUS),
        ((TREE, PREVIOUS), Present, TREE),
    ],
    ids=["neither", "target", "previous", "both"],
)
@pytest.mark.parametrize("stage", [(), (STAGED,)], ids=["no-stage", "stage"])
def test_a_run_starts_without_what_a_stopped_run_left(
    tmp_path: Path,
    found: tuple[str, ...],
    place: type[Absent | Present],
    kept: str | None,
    stage: tuple[str, ...],
) -> None:
    for name in (*found, *stage):
        (tmp_path / name).mkdir()
        _ = (tmp_path / name / "from.txt").write_text(name)
    expected: Place = place(tmp_path / TREE)
    assert recover(tmp_path / TREE) == expected
    assert trees(tmp_path) == ({} if kept is None else {TREE: {"from.txt": kept.encode()}})


def test_a_refused_run_still_returns_the_earlier_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    before = earlier(tmp_path)
    _ = (tmp_path / TREE).rename(tmp_path / PREVIOUS)
    monkeypatch.setattr(claude_marketplace, "ROOT", tmp_path)
    monkeypatch.setenv("XCHG_HOME", str(tmp_path))
    assert main() == 1
    assert "XCHG_NOT_PINNED" in capsys.readouterr().err
    assert trees(tmp_path) == {TREE: before}


def test_a_previous_directory_that_stays_is_named_and_is_no_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    left = tmp_path / PREVIOUS

    def written(_run: Run, _place: Place) -> Outcome:
        return WrittenBesidePrevious(left, StepError("busy"))

    monkeypatch.setattr(claude_marketplace, "write", written)
    monkeypatch.delenv("XCHG_HOME", raising=False)
    assert main() == 0
    assert json.loads(capsys.readouterr().err) == {
        "type": "PREVIOUS_NOT_REMOVED",
        "path": str(left),
        "message": "busy",
    }


@pytest.mark.parametrize("name", [STAGED, PREVIOUS])
def test_git_ignores_what_a_stopped_run_leaves(name: str) -> None:
    path = f"{name}/marketplace.json"
    assert xchg_project.git(ROOT, "ls-files", "--", name) == ""
    assert xchg_project.git(ROOT, "check-ignore", "--", path) == path
    marked = xchg_project.git(ROOT, "check-attr", "linguist-generated", "--", path)
    assert marked == f"{path}: linguist-generated: unspecified"


def test_xchg_check_has_no_finding_for_the_committed_directory(run: Run) -> None:
    result = xchg_project.launch(
        run.xchg.home, "check", "--from", Harness.CLAUDE.xchg_host, "--source", str(ROOT)
    )
    assert result.returncode == 0, result.stderr
    assert table(json.loads(result.stdout))["findings"] == []


def test_each_source_is_where_the_bundle_is_published() -> None:
    assert BUNDLES[BUNDLES.index("--bundles-ref") + 1] == Destination.CLAUDE.value


def test_a_source_that_xchg_refuses_keeps_the_earlier_directory(run: Run, tmp_path: Path) -> None:
    tables(run.frozen.model["plugins"])[0]["presentation"] = {"brandColor": "green"}
    before = earlier(tmp_path)
    with pytest.raises(XchgError, match="brandColor"):
        _ = write(run, recover(tmp_path / TREE))
    assert trees(tmp_path) == {TREE: before}


def test_an_xchg_that_is_not_the_pin_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XCHG_HOME", str(tmp_path))
    before = files(ROOT / TREE)
    assert main() == 1
    assert "XCHG_NOT_PINNED" in capsys.readouterr().err
    assert files(ROOT / TREE) == before
