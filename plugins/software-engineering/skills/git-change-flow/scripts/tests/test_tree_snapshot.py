"""Exercise tree_snapshot.py against real temporary repositories (written with git 2.43.0)."""

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from collections.abc import Callable
from importlib.machinery import ModuleSpec
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "tree_snapshot.py"
SPEC: ModuleSpec | None = importlib.util.spec_from_file_location("tree_snapshot", SCRIPT)
assert SPEC is not None
assert SPEC.loader is not None
MODULE: ModuleType = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)
run: Callable[[list[str]], tuple[dict[str, object], int]] = MODULE.run

USER_FILE = "notes/mine é.txt"


def git(root: Path, *arguments: str) -> str:
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
    local = ("-c", "commit.gpgSign=false", "-c", "protocol.file.allow=always")
    command = ["git", *identity, *local, *arguments]
    return subprocess.run(command, cwd=root, capture_output=True, text=True, check=True).stdout


def write(root: Path, name: str, content: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(content)


def commit_all(root: Path) -> None:
    _ = git(root, "add", "-A")
    _ = git(root, "commit", "-q", "-m", "change")


def new_repository(root: Path) -> Path:
    root.mkdir()
    _ = git(root, "init", "-q", "-b", "main")
    write(root, ".gitignore", "ignored/\n")
    for name in ("src/a.txt", "src2/b.txt", "other.txt", USER_FILE):
        write(root, name, "base\n")
    commit_all(root)
    return root


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return new_repository(tmp_path / "work tree")


def capture(root: Path) -> tuple[dict[str, object], int]:
    return run(["capture", "--root", str(root), "--out", str(root.parent / "before.json")])


def compare(root: Path, *permit: str) -> tuple[dict[str, object], int]:
    before = str(root.parent / "before.json")
    grant = ["--permit", *permit] if permit else []
    return run(["compare", "--root", str(root), "--before", before, *grant])


def verdict(root: Path, *permit: str) -> tuple[object, int, dict[object, object]]:
    """Return the outcome, the exit code and the kind of change for each reported path."""
    report, code = compare(root, *permit)
    changes: list[dict[str, object]] = json.loads(json.dumps(report.get("changes", [])))
    return report["type"], code, {change["path"]: change["change"] for change in changes}


def start(root: Path) -> None:
    report, code = capture(root)
    assert (report["type"], code) == ("CAPTURED", 0), report


def digest(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


def test_capture_records_each_layer_and_excludes_ignored_files(repo: Path) -> None:
    write(repo, "src/a.txt", "staged\n")
    _ = git(repo, "add", "src/a.txt")
    write(repo, "src/a.txt", "unstaged\n")
    write(repo, "ignored/x", "x")
    write(repo, "new file ü.txt", "new\n")
    _ = git(repo, "mv", "other.txt", "renamed.txt")
    (repo / "src2/b.txt").unlink()
    (repo / USER_FILE).chmod(0o755)
    start(repo)
    document = json.loads((repo.parent / "before.json").read_text())
    head = git(repo, "rev-parse", "HEAD").strip()
    assert (document["commit"], document["branch"]) == (head, "main")
    entries = document["entries"]
    assert {path: entry["status"] for path, entry in entries.items()} == {
        "src/a.txt": "MM",
        "new file ü.txt": "??",
        "other.txt": "D.",
        "renamed.txt": "A.",
        "src2/b.txt": ".D",
        USER_FILE: ".M",
    }
    assert entries["src/a.txt"]["worktree"] == {"mode": "100644", "digest": digest("unstaged\n")}
    assert entries[USER_FILE]["worktree"] == {"mode": "100755", "digest": digest("base\n")}
    assert entries["src2/b.txt"]["worktree"] is None


def test_neither_command_writes_the_index_or_a_ref(repo: Path) -> None:
    write(repo, "src/a.txt", "dirty\n")
    # A new timestamp on a clean file makes a plain `git status` rewrite the index.
    os.utime(repo / "other.txt", (1, 1))
    index = (repo / ".git/index").read_bytes()
    refs, objects = git(repo, "for-each-ref"), git(repo, "count-objects")
    start(repo)
    assert verdict(repo) == ("UNCHANGED", 0, {})
    assert (repo / ".git/index").read_bytes() == index
    assert (git(repo, "for-each-ref"), git(repo, "count-objects")) == (refs, objects)
    _ = git(repo, "status")
    assert (repo / ".git/index").read_bytes() != index


def test_a_user_change_is_reported_only_when_its_bytes_change(repo: Path) -> None:
    write(repo, USER_FILE, "user work\n")
    write(repo, "untracked by user", "user work\n")
    start(repo)
    write(repo, "src/a.txt", "agent\n")
    assert verdict(repo, "src") == ("WITHIN_GRANT", 0, {"src/a.txt": "MODIFIED"})
    write(repo, USER_FILE, "user work, edited\n")
    (repo / "untracked by user").unlink()
    assert verdict(repo, "src") == (
        "OUTSIDE_GRANT",
        1,
        {"src/a.txt": "MODIFIED", USER_FILE: "MODIFIED", "untracked by user": "REMOVED"},
    )


def test_a_reverted_user_change_is_reported(repo: Path) -> None:
    write(repo, USER_FILE, "user work\n")
    start(repo)
    _ = git(repo, "checkout", "--", USER_FILE)
    assert verdict(repo, "src") == ("OUTSIDE_GRANT", 1, {USER_FILE: "MODIFIED"})


def test_permit_matches_whole_path_components(repo: Path) -> None:
    start(repo)
    write(repo, "src2/b.txt", "agent\n")
    assert verdict(repo, "src") == ("OUTSIDE_GRANT", 1, {"src2/b.txt": "MODIFIED"})
    assert verdict(repo, "src2/") == ("WITHIN_GRANT", 0, {"src2/b.txt": "MODIFIED"})
    assert verdict(repo, "src2/b.txt")[0] == "WITHIN_GRANT"
    assert verdict(repo)[0] == "OUTSIDE_GRANT"


@pytest.mark.parametrize("path", ["/src", "../src", "src/../other.txt", ".", "", "a//b", "C:\\x"])
def test_permit_rejects_a_path_that_is_not_literal(repo: Path, path: str) -> None:
    start(repo)
    report, code = compare(repo, path)
    assert (report["type"], code) == ("INVALID_ARGUMENTS", 2)


def test_commits_after_the_capture_are_compared(repo: Path) -> None:
    write(repo, USER_FILE, "user work\n")
    start(repo)
    _ = git(repo, "switch", "-q", "-c", "topic")
    write(repo, "src/a.txt", "agent\n")
    _ = git(repo, "commit", "-q", "-m", "agent", "src/a.txt")
    assert verdict(repo, "src") == ("WITHIN_GRANT", 0, {"src/a.txt": "MODIFIED"})
    write(repo, "other.txt", "agent\n")
    _ = git(repo, "commit", "-q", "-m", "agent", "other.txt")
    # Restoring the file does not take the change out of the commit.
    write(repo, "other.txt", "base\n")
    assert verdict(repo, "src")[:2] == ("OUTSIDE_GRANT", 1)


def test_recording_user_work_is_evidence_but_not_a_byte_change(repo: Path) -> None:
    write(repo, USER_FILE, "user work\n")
    write(repo, "mine.txt", "user work\n")
    start(repo)
    commit_all(repo)
    report, code = compare(repo, "src")
    assert (report["type"], code) == ("UNCHANGED", 0)
    assert report["recorded_since"] == ["mine.txt", USER_FILE]


def test_undoing_a_staged_deletion_loses_no_bytes(repo: Path) -> None:
    _ = git(repo, "rm", "-q", "--cached", "other.txt")
    start(repo)
    assert compare(repo)[0]["recorded_since"] == []
    _ = git(repo, "add", "other.txt")
    report, code = compare(repo)
    assert (report["type"], code) == ("UNCHANGED", 0)
    assert report["recorded_since"] == ["other.txt"]


def test_lost_staged_content_is_reported(repo: Path) -> None:
    write(repo, USER_FILE, "staged by user\n")
    _ = git(repo, "add", USER_FILE)
    write(repo, USER_FILE, "later edit\n")
    start(repo)
    assert verdict(repo, "src") == ("UNCHANGED", 0, {})
    _ = git(repo, "add", USER_FILE)
    assert verdict(repo, "src") == ("OUTSIDE_GRANT", 1, {USER_FILE: "RECORDED_ONLY"})


def test_rename_out_of_the_grant_lists_both_sides(repo: Path) -> None:
    start(repo)
    _ = git(repo, "mv", "src/a.txt", "moved.txt")
    expected = {"moved.txt": "ADDED", "src/a.txt": "REMOVED"}
    assert verdict(repo, "src") == ("OUTSIDE_GRANT", 1, expected)
    _ = git(repo, "commit", "-q", "-m", "rename")
    assert verdict(repo, "src") == ("OUTSIDE_GRANT", 1, expected)
    assert verdict(repo, "src", "moved.txt") == ("WITHIN_GRANT", 0, expected)


def test_mode_only_change(repo: Path) -> None:
    write(repo, USER_FILE, "user work\n")
    start(repo)
    (repo / "other.txt").chmod(0o755)
    (repo / USER_FILE).chmod(0o755)
    report, code = compare(repo, "src")
    assert (report["type"], code) == ("OUTSIDE_GRANT", 1)
    common = {"change": "MODIFIED", "before_mode": "100644", "after_mode": "100755"}
    assert report["changes"] == [
        {"path": path, **common, "permitted": False} for path in (USER_FILE, "other.txt")
    ]


def test_ignored_files_are_excluded(repo: Path) -> None:
    start(repo)
    write(repo, "ignored/output", "x")
    assert verdict(repo) == ("UNCHANGED", 0, {})
    write(repo, "not ignored", "x")
    assert verdict(repo) == ("OUTSIDE_GRANT", 1, {"not ignored": "ADDED"})


def test_symlinks_are_compared_by_target_and_never_followed(repo: Path) -> None:
    outside = repo.parent / "outside"
    write(outside, "b.txt", "base\n")
    (repo / "link").symlink_to(outside)
    start(repo)
    write(outside, "b.txt", "changed outside\n")
    assert verdict(repo) == ("UNCHANGED", 0, {})
    (repo / "link").unlink()
    (repo / "link").symlink_to(repo)
    assert verdict(repo) == ("OUTSIDE_GRANT", 1, {"link": "MODIFIED"})


def test_a_directory_replaced_by_a_link_removes_the_captured_file(repo: Path) -> None:
    write(repo, "src2/b.txt", "user work\n")
    start(repo)
    _ = (repo / "src2").rename(repo.parent / "elsewhere")
    (repo / "src2").symlink_to(repo.parent / "elsewhere")
    assert verdict(repo, "src")[2] == {"src2": "ADDED", "src2/b.txt": "REMOVED"}


def test_a_dirty_submodule_and_a_nested_repository_are_compared_by_state(repo: Path) -> None:
    library = new_repository(repo.parent / "library")
    _ = git(repo, "submodule", "add", "-q", str(library), "vendor lib")
    commit_all(repo)
    write(repo, "vendor lib/other.txt", "user work\n")
    _ = new_repository(repo / "nested")
    start(repo)
    assert verdict(repo) == ("UNCHANGED", 0, {})
    write(repo, "vendor lib/other.txt", "agent\n")
    write(repo, "nested/fresh", "agent\n")
    expected = {"nested": "MODIFIED", "vendor lib": "MODIFIED"}
    assert verdict(repo, "src") == ("OUTSIDE_GRANT", 1, expected)


def with_submodule(repo: Path) -> Path:
    library = new_repository(repo.parent / "library")
    _ = git(repo, "submodule", "add", "-q", str(library), "vendor")
    commit_all(repo)
    return repo / "vendor"


def test_a_file_in_an_uninitialized_submodule_is_a_change(repo: Path) -> None:
    _ = with_submodule(repo)
    linked = repo.parent / "linked"
    _ = git(repo, "worktree", "add", "-q", str(linked))
    start(linked)
    assert verdict(linked) == ("UNCHANGED", 0, {})
    write(linked, "vendor/agent.txt", "agent\n")
    expected = {"vendor": "HIDDEN_FROM_GIT"}
    assert verdict(linked, "src") == ("OUTSIDE_GRANT", 1, expected)


def test_a_submodule_without_its_repository_is_compared_by_content(repo: Path) -> None:
    vendor = with_submodule(repo)
    (vendor / ".git").unlink()
    start(repo)
    assert verdict(repo) == ("UNCHANGED", 0, {})
    write(vendor, "src/a.txt", "agent\n")
    assert verdict(repo, "src") == ("OUTSIDE_GRANT", 1, {"vendor": "MODIFIED"})


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_index_flags_inside_a_submodule_do_not_hide_a_change(repo: Path, flag: str) -> None:
    vendor = with_submodule(repo)
    start(repo)
    _ = git(vendor, "update-index", flag, "other.txt")
    write(vendor, "other.txt", "agent\n")
    assert verdict(repo, "src") == ("OUTSIDE_GRANT", 1, {"vendor": "HIDDEN_FROM_GIT"})
    start_again = repo.parent / "before.json"
    start_again.unlink()
    start(repo)
    write(vendor, "other.txt", "agent again\n")
    assert verdict(repo, "src") == ("OUTSIDE_GRANT", 1, {"vendor": "MODIFIED"})


def test_a_replacement_object_does_not_hide_a_commit(repo: Path) -> None:
    start(repo)
    write(repo, "other.txt", "agent\n")
    commit_all(repo)
    _ = git(repo, "replace", "HEAD~1", "HEAD")
    assert verdict(repo, "src") == ("OUTSIDE_GRANT", 1, {"other.txt": "MODIFIED"})


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_index_flags_do_not_hide_a_change(repo: Path, flag: str) -> None:
    _ = git(repo, "update-index", flag, "other.txt")
    start(repo)
    assert verdict(repo) == ("UNCHANGED", 0, {})
    write(repo, "other.txt", "agent\n")
    _ = git(repo, "update-index", flag, "src2/b.txt")
    expected = {"other.txt": "MODIFIED", "src2/b.txt": "HIDDEN_FROM_GIT"}
    assert verdict(repo, "src") == ("OUTSIDE_GRANT", 1, expected)


def test_rewritten_history_is_not_compared(repo: Path) -> None:
    write(repo, "src/a.txt", "second\n")
    commit_all(repo)
    start(repo)
    _ = git(repo, "commit", "-q", "--amend", "-m", "amended")
    report, code = compare(repo, "src")
    assert (report["type"], code) == ("HISTORY_REWRITTEN", 1)


def test_unborn_head_is_a_named_outcome(tmp_path: Path) -> None:
    root = tmp_path / "empty"
    root.mkdir()
    _ = git(root, "init", "-q")
    report, code = capture(root)
    assert (report["type"], code) == ("UNBORN_HEAD", 2)
    assert not (tmp_path / "before.json").exists()


def test_capture_refuses_an_output_inside_the_repository(repo: Path) -> None:
    linked = repo.parent / "linked"
    _ = git(repo, "worktree", "add", "-q", str(linked))
    for out in (repo / "x.json", repo / "src/x.json", repo / ".git/x.json", linked / "x.json"):
        report, code = run(["capture", "--root", str(repo), "--out", str(out)])
        assert (report["type"], code) == ("OUTPUT_INSIDE_REPOSITORY", 2)
        assert not out.exists()


def test_capture_keeps_the_first_snapshot(repo: Path) -> None:
    start(repo)
    first = (repo.parent / "before.json").read_bytes()
    write(repo, "other.txt", "agent\n")
    report, code = capture(repo)
    assert (report["type"], code) == ("OUTPUT_UNAVAILABLE", 2)
    assert (repo.parent / "before.json").read_bytes() == first


def test_root_must_be_the_top_of_a_worktree(repo: Path) -> None:
    for root in (repo / "src", repo.parent, repo / "absent", repo / "other.txt"):
        out = str(repo.parent / "before.json")
        report, code = run(["capture", "--root", str(root), "--out", out])
        assert (report["type"], code) == ("NOT_A_WORKTREE_ROOT", 2)


def test_unusable_snapshots_have_their_own_outcomes(repo: Path) -> None:
    before = repo.parent / "before.json"
    assert compare(repo)[0]["type"] == "SNAPSHOT_UNREADABLE"
    write(repo, "other.txt", "user work\n")
    start(repo)
    document = json.loads(before.read_text())
    entry = {**document["entries"]["other.txt"], "worktree": "x"}
    cases: list[tuple[str, dict[str, object]]] = [
        ("SNAPSHOT_FOREIGN", {"root": str(repo.parent)}),
        ("CAPTURED_COMMIT_MISSING", {"commit": "0" * 40}),
        ("SNAPSHOT_INVALID", {"commit": "HEAD"}),
        ("SNAPSHOT_INVALID", {"schema_version": 2}),
        ("SNAPSHOT_INVALID", {"entries": {"other.txt": entry}}),
        ("SNAPSHOT_INVALID", {"extra": 1}),
    ]
    for outcome, delta in cases:
        _ = before.write_text(json.dumps({**document, **delta}))
        report, code = compare(repo)
        assert (report["type"], code) == (outcome, 2), delta
    for raw in (b"", b"{", b"[]", b"\xff"):
        _ = before.write_bytes(raw)
        assert compare(repo)[0]["type"] == "SNAPSHOT_INVALID"


def test_missing_git_is_a_named_outcome(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(repo.parent))
    report, code = capture(repo)
    assert (report["type"], code) == ("GIT_UNAVAILABLE", 2)


def test_command_prints_one_json_object(repo: Path) -> None:
    before = str(repo.parent / "before.json")
    command = ["uv", "run", "--locked", "--script", str(SCRIPT)]
    # Git sets these variables while a hook runs.
    environment = {**os.environ, "GIT_DIR": "/nonexistent", "GIT_INDEX_FILE": "/nonexistent"}

    def invoke(*arguments: str) -> tuple[object, int]:
        result = subprocess.run(
            [*command, *arguments], capture_output=True, text=True, check=False, env=environment
        )
        return json.loads(result.stdout)["type"], result.returncode

    assert invoke("capture", "--root", str(repo), "--out", before) == ("CAPTURED", 0)
    write(repo, "other.txt", "agent\n")
    assert invoke("compare", "--root", str(repo), "--before", before) == ("OUTSIDE_GRANT", 1)
    assert invoke("compare") == ("INVALID_ARGUMENTS", 2)
