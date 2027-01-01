"""The Claude marketplace on the default branch comes from the pinned xchg.

`MARKETPLACE` holds the values that Claude reads when a person adds the repository without a
branch. The bytes come from xchg alone, so the tests compare the committed tree with a new one.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import xchg_project
from claude_marketplace import main, write
from source_admission import Frozen
from xchg_ir import Harness, remote_marketplace
from xchg_project import Output, Run, XchgError

from tools.generated import Artifact, GitFailed, generator, read_inventory
from tools.publish import Destination

from .decoded import table, tables

ROOT = Path(__file__).resolve().parents[2]
TREE = ".claude-plugin"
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


def test_xchg_reads_the_directory_back_unchanged(run: Run) -> None:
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
