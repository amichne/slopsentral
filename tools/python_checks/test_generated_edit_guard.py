"""Generated edit guard: Git attributes alone decide whether an edit target is generated.

Each case builds a real Git repository, because the facts under test are what `git check-attr`
reports. File contents never matter: a comment that claims a file is generated changes nothing.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from .decoded import table

if TYPE_CHECKING:
    from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "source/hooks/generated-edit-guard.py"
_loader = SourceFileLoader("generated_edit_guard", str(HOOK))
_spec = importlib.util.spec_from_loader(_loader.name, _loader)
assert _spec is not None
guard: ModuleType = importlib.util.module_from_spec(_spec)
sys.modules[_loader.name] = guard
_loader.exec_module(guard)

ATTRIBUTES = """\
/install.sh linguist-generated generator=installer
/docs/snippets/** linguist-generated=true generator=docs-pages
/vendor.js linguist-generated
/off.txt linguist-generated=false generator=installer
/odd.txt linguist-generated=maybe
*.lock linguist-generated generator=recorded
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _ = subprocess.run(("git", "init", "-q", str(root)), check=True)
    _ = (root / ".gitattributes").write_text(ATTRIBUTES)
    return root


def event(tool: str, cwd: Path, **arguments: str) -> dict[str, object]:
    return {"tool_name": tool, "cwd": str(cwd), "tool_input": dict(arguments)}


def reason(decision: dict[str, object] | None) -> str:
    assert decision is not None
    output = table(decision["hookSpecificOutput"])
    assert output["permissionDecision"] == "deny"
    explanation = output["permissionDecisionReason"]
    assert isinstance(explanation, str)
    return explanation


def test_an_attributed_file_is_denied_and_its_generator_named(repo: Path) -> None:
    denied = reason(guard.decide(event("Edit", repo, file_path=str(repo / "install.sh"))))
    assert "linguist-generated generator=installer" in denied
    nested = reason(guard.decide(event("Write", repo, file_path="docs/snippets/a/page.mdx")))
    assert "generator=docs-pages" in nested


def test_a_recorded_capture_is_denied_as_a_capture(repo: Path) -> None:
    denied = reason(guard.decide(event("Write", repo, file_path="scripts/tool.py.lock")))
    assert "linguist-generated generator=recorded" in denied
    assert "only the tool that captured it may replace it" in denied


def test_every_file_this_repository_attributes_is_denied() -> None:
    """One file per artifact tree, and every other attributed file, including recorded ones."""
    listed = subprocess.run(
        ("git", "ls-files", "-z"), cwd=ROOT, capture_output=True, check=True
    ).stdout
    attributes = subprocess.run(
        ("git", "check-attr", "-z", "--stdin", "generator"),
        cwd=ROOT,
        input=listed,
        capture_output=True,
        check=True,
    ).stdout.decode()
    fields = attributes.split("\0")
    owners = {fields[i]: fields[i + 2] for i in range(0, len(fields) - 2, 3)}
    attributed = {path: owner for path, owner in owners.items() if owner != "unspecified"}
    # Each published tree holds hundreds of files under one pattern; one file stands for each.
    sampled: dict[str, tuple[str, str]] = {}
    for path, owner in sorted(attributed.items()):
        tree = path.startswith((".agents/plugins/", ".github/plugin/"))
        _ = sampled.setdefault(path.split("/", 1)[0] if tree else path, (path, owner))
    owners_sampled = {owner for _, owner in sampled.values()}
    assert {"marketplaces", "catalogs", "glossary", "recorded"} <= owners_sampled
    for path, owner in sampled.values():
        denied = reason(guard.decide(event("Edit", ROOT, file_path=path)))
        assert f"generator={owner}" in denied, path


def test_a_mark_without_a_generator_is_still_denied(repo: Path) -> None:
    denied = reason(guard.decide(event("Edit", repo, file_path=str(repo / "vendor.js"))))
    assert "attributes mark it linguist-generated." in denied


def test_attributes_decide_even_for_a_file_that_does_not_exist_yet(repo: Path) -> None:
    assert not (repo / "docs/snippets/new.mdx").exists()
    assert guard.decide(event("Write", repo, file_path="docs/snippets/new.mdx")) is not None


def test_contents_never_matter(repo: Path) -> None:
    claimed = repo / "notes.md"
    _ = claimed.write_text("# Generated from somewhere.\n// @generated\n")
    assert guard.decide(event("Edit", repo, file_path=str(claimed))) is None


@pytest.mark.parametrize("name", ["off.txt", "README.md"])
def test_an_unmarked_or_turned_off_file_is_allowed(repo: Path, name: str) -> None:
    assert guard.decide(event("Edit", repo, file_path=str(repo / name))) is None


def test_a_mark_value_git_does_not_define_fails_closed(repo: Path) -> None:
    denied = reason(guard.decide(event("Edit", repo, file_path=str(repo / "odd.txt"))))
    assert "linguist-generated=maybe" in denied


def test_a_path_outside_any_repository_is_allowed(tmp_path: Path) -> None:
    loose = tmp_path / "loose" / "install.sh"
    loose.parent.mkdir()
    assert guard.decide(event("Write", tmp_path, file_path=str(loose))) is None


def test_relative_paths_need_the_hosts_working_directory() -> None:
    assert guard.decide({"tool_name": "Edit", "tool_input": {"file_path": "install.sh"}}) is None


def test_every_edit_tool_shape_is_checked(repo: Path) -> None:
    patch = "*** Begin Patch\n*** Update File: install.sh\n@@\n-a\n+b\n*** End Patch\n"
    for decision in (
        guard.decide(event("MultiEdit", repo, file_path="install.sh")),
        guard.decide(event("NotebookEdit", repo, notebook_path="install.sh")),
        guard.decide(event("apply_patch", repo, input=patch)),
        guard.decide(event("apply_patch", repo, command=patch)),
    ):
        assert "generator=installer" in reason(decision)
    assert guard.decide(event("Read", repo, file_path="install.sh")) is None


# One literal patch for each header of a Codex patch. Every one of them changes `install.sh`.
ADD = "*** Begin Patch\n*** Add File: install.sh\n+b\n*** End Patch\n"
UPDATE = "*** Begin Patch\n*** Update File: install.sh\n@@\n-a\n+b\n*** End Patch\n"
DELETE = "*** Begin Patch\n*** Delete File: install.sh\n*** End Patch\n"
MOVE_INTO = (
    "*** Begin Patch\n*** Update File: notes.txt\n*** Move to: install.sh\n"
    "@@\n-a\n+b\n*** End Patch\n"
)
MOVE_AWAY = (
    "*** Begin Patch\n*** Update File: install.sh\n*** Move to: notes.txt\n"
    "@@\n-a\n+b\n*** End Patch\n"
)


MOVE_INTO_SPACES = (
    "*** Begin Patch\n*** Update File: notes.txt  \n*** Move to: install.sh \t \n"
    "@@\n-a\n+b\n*** End Patch\n"
)
MOVE_INTO_CRLF = (
    "*** Begin Patch\r\n*** Update File: notes.txt\r\n*** Move to: install.sh\r\n"
    "@@\r\n-a\r\n+b\r\n*** End Patch\r\n"
)


@pytest.mark.parametrize(
    "patch", [ADD, UPDATE, DELETE, MOVE_INTO, MOVE_AWAY, MOVE_INTO_SPACES, MOVE_INTO_CRLF]
)
def test_every_patch_header_names_an_edited_file(repo: Path, patch: str) -> None:
    denied = reason(guard.decide(event("apply_patch", repo, command=patch)))
    assert denied.startswith(f"{repo / 'install.sh'} is generated")
    authored = patch.replace("install.sh", "authored.sh")
    assert guard.decide(event("apply_patch", repo, command=authored)) is None


def test_a_patch_header_inside_the_new_text_names_no_file(repo: Path) -> None:
    patch = "*** Begin Patch\n*** Add File: notes.txt\n+*** Move to: install.sh\n*** End Patch\n"
    assert guard.decide(event("apply_patch", repo, command=patch)) is None


def test_a_long_patch_header_is_read_in_linear_time(repo: Path) -> None:
    """A search that tries each space as the end of the path needs minutes for this line."""
    patch = f"*** Begin Patch\n*** Update File: a{' ' * 200_000}b\n*** End Patch\n"
    denied = subprocess.run(
        (sys.executable, str(HOOK)),
        input=json.dumps(event("apply_patch", repo, command=patch)),
        capture_output=True,
        text=True,
        timeout=20,
        check=True,
    )
    # No command line can hold this path, so Git cannot answer and the guard fails closed.
    explanation = reason(table(json.loads(denied.stdout)))
    assert explanation.startswith(f"Cannot tell whether {repo / 'a'} ")


def test_an_unreadable_attribute_fails_closed(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", "")
    denied = reason(guard.decide(event("Edit", repo, file_path="README.md")))
    assert denied.startswith("Cannot tell whether")


def test_the_hook_process_speaks_the_host_protocol(repo: Path) -> None:
    payload = json.dumps(event("Edit", repo, file_path="install.sh"))
    denied = subprocess.run(
        (sys.executable, str(HOOK)), input=payload, capture_output=True, text=True, check=True
    )
    assert json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    allowed = subprocess.run(
        (sys.executable, str(HOOK)), input="not json", capture_output=True, text=True, check=True
    )
    assert allowed.stdout == ""
