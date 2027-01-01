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

import claude_marketplace
import pytest
import xchg_project
from claude_marketplace import main, write
from source_admission import Frozen
from xchg_ir import Harness, JsonObject, remote_marketplace
from xchg_project import Output, Run, XchgError

from tools.generated import Artifact, GitFailed, generator, read_inventory
from tools.publish import Destination

from .decoded import table, tables

ROOT = Path(__file__).resolve().parents[2]
TREE = ".claude-plugin"
STAGED = ".claude-plugin.staged"
# Python announces each of these steps to an audit hook before the step occurs.
STEPS = frozenset(
    {
        *("open", "os.mkdir", "os.rename", "os.remove", "os.rmdir"),
        *("shutil.copytree", "shutil.rmtree", "ctypes.dlsym"),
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
MARKETPLACE: dict[str, object] = {
    "name": "slopsentral",
    "owner": {"name": "Amichne"},
    "description": "Kotlin-first engineering with proof-preserving design, focused tests, and "
    "locked uv Python automation.",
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
        "plugins": [{"name": name, "description": f"The {name} kit."} for name in names],
    }


@pytest.fixture
def run(tmp_path: Path) -> Run:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    frozen = Frozen({}, {}, model("one", "two"))
    return Run(ROOT, frozen, workspace, xchg_project.checkout(), tmp_path)


class StepError(OSError):
    """The failure that a test puts into one step."""


@dataclass
class Steps:
    """An audit hook: it records what `target` holds before each step, and fails step `fail_at`.

    Python cannot remove an audit hook, so `active` stops it after the test.
    """

    target: Path
    fail_at: int = 0
    thread: int = field(default_factory=threading.get_ident)
    active: bool = False
    seen: list[dict[str, bytes]] = field(default_factory=list)
    injected: StepError | None = None

    def __call__(self, event: str, _: tuple[object, ...]) -> None:
        if not self.active or event not in STEPS or threading.get_ident() != self.thread:
            return
        self.active = False
        self.seen.append(files(self.target))
        self.active = True
        if len(self.seen) == self.fail_at:
            self.injected = StepError(event)
            raise self.injected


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
    document = remote_marketplace(run.frozen.model)
    write(document, run, target)
    out = tmp_path / "out"
    assert xchg_project.project_document(Harness.CLAUDE, document, run, Output(ROOT, out)) == []
    assert files(target) == files(out / TREE)
    assert files(target).keys() == {"marketplace.json", "xchg-lock.json"}
    found = table(json.loads((target / "marketplace.json").read_bytes()))
    assert [(p["name"], p["description"]) for p in tables(found["plugins"])] == [
        ("one", "The one kit."),
        ("two", "The two kit."),
    ]
    assert found["owner"] == {"name": "Owner", "email": "owner@example.org"}


def test_a_failed_copy_keeps_the_earlier_directory(
    run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unreadable(harness: Harness, document: JsonObject, run: Run, out: Output) -> list[object]:
        found = xchg_project.project_document(harness, document, run, out)
        (out.path / TREE / "unreadable.json").symlink_to("absent")
        return found

    monkeypatch.setattr(claude_marketplace, "project_document", unreadable)
    repository = tmp_path / "repository"
    before = earlier(repository)
    with pytest.raises(OSError, match=r"unreadable\.json"):
        write(remote_marketplace(run.frozen.model), run, repository / TREE)
    assert files(repository / TREE) == before
    assert [path.name for path in repository.iterdir()] == [TREE]


def test_the_directory_is_whole_before_each_step_and_after_a_failed_one(
    run: Run, tmp_path: Path
) -> None:
    document = remote_marketplace(run.frozen.model)
    complete = tmp_path / "complete" / TREE
    complete.parent.mkdir()
    write(document, run, complete)
    after = files(complete)
    steps = Steps(complete)
    sys.addaudithook(steps)
    finished = False
    while not finished:
        steps.fail_at += 1
        scratch = tmp_path / str(steps.fail_at)
        before = earlier(scratch)
        steps.target, steps.injected = scratch / TREE, None
        steps.seen.clear()
        steps.active = True
        try:
            write(document, replace(run, scratch=scratch), steps.target)
            finished = True
        except OSError as error:
            # `copytree` puts the failures of a copy into its own `shutil.Error`.
            if error is not steps.injected and not isinstance(error, shutil.Error):
                raise
        finally:
            steps.active = False
        step = f"step {steps.fail_at}: {steps.injected!r}"
        assert finished == (steps.injected is None), step
        left = files(steps.target)
        assert all(found in (before, after) for found in (*steps.seen, left)), step
        assert left == after or not (scratch / STAGED).exists(), step
    assert steps.fail_at > 1
    assert files(steps.target) == after


def test_a_write_removes_what_a_killed_run_left(run: Run, tmp_path: Path) -> None:
    repository = tmp_path / "repository"
    _ = earlier(repository)
    (repository / STAGED).mkdir()
    _ = (repository / STAGED / "left.json").write_text("{}")
    write(remote_marketplace(run.frozen.model), run, repository / TREE)
    assert files(repository / TREE).keys() == {"marketplace.json", "xchg-lock.json"}
    assert [path.name for path in repository.iterdir()] == [TREE]


def test_git_neither_tracks_the_stage_nor_marks_it_as_generated() -> None:
    tracked = xchg_project.git(ROOT, "ls-files", "--", STAGED)
    path = f"{STAGED}/marketplace.json"
    marked = xchg_project.git(ROOT, "check-attr", "linguist-generated", "--", path)
    assert (tracked, marked) == ("", f"{path}: linguist-generated: unspecified")


def test_xchg_check_has_no_finding_for_the_committed_directory(run: Run) -> None:
    result = xchg_project.launch(
        run.xchg.home, "check", "--from", Harness.CLAUDE.xchg_host, "--source", str(ROOT)
    )
    assert result.returncode == 0, result.stderr
    assert table(json.loads(result.stdout))["findings"] == []


def test_each_source_is_where_the_bundle_is_published() -> None:
    plugins = tables(remote_marketplace(model("one"))["plugins"])
    spec = table(table(plugins[0]["source"])["spec"])
    assert spec["ref"] == Destination.CLAUDE.value
    assert spec["path"] == "plugins/one"


def test_a_plugin_that_xchg_omits_keeps_the_earlier_directory(run: Run, tmp_path: Path) -> None:
    document = remote_marketplace(run.frozen.model)
    table(tables(document["plugins"])[0]["source"])["host"] = "codex"
    target = tmp_path / TREE
    target.mkdir()
    _ = (target / "marketplace.json").write_text("earlier")
    with pytest.raises(XchgError, match=r"MARKETPLACE_CHANGED.*OMITTED"):
        write(document, run, target)
    assert files(target) == {"marketplace.json": b"earlier"}


def test_an_xchg_that_is_not_the_pin_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XCHG_HOME", str(tmp_path))
    before = files(ROOT / TREE)
    assert main() == 1
    assert "XCHG_NOT_PINNED" in capsys.readouterr().err
    assert files(ROOT / TREE) == before
