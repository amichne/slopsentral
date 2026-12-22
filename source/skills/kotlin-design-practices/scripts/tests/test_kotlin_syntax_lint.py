"""Decisions run in process with ast-grep-py 0.51.3 and the installed Git; one test starts the CLI."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, cast

import pytest
import yaml

if TYPE_CHECKING:
    from collections.abc import Callable

SKILL = Path(__file__).resolve().parents[2]
SCRIPT = SKILL / "scripts/kotlin_syntax_lint.py"
LINT_ASSETS = SKILL / "assets/syntax-lint"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("kotlin_syntax_lint", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


lint: ModuleType = load_script()

type Evidence = dict[str, object]
type Capture = pytest.CaptureFixture[str]


def run(capsys: Capture, *arguments: str | Path) -> tuple[int, Evidence]:
    code = lint.main([str(argument) for argument in arguments])
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    evidence = cast("Evidence", json.loads(lines[0]))
    assert evidence["schema_version"] == 1
    return code, evidence


def rows(evidence: Evidence, name: str, *fields: str) -> list[tuple[object, ...]]:
    entries = cast("list[dict[str, object]]", evidence[name])
    return [tuple(entry[field] for field in fields) for entry in entries]


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(text, encoding="utf-8")
    return path


def git(repository: Path, *arguments: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid")
    _ = subprocess.run(
        ["git", *identity, "-c", "commit.gpgsign=false", *arguments],
        cwd=repository,
        check=True,
        capture_output=True,
    )


def commit(repository: Path) -> None:
    git(repository, "add", "--all")
    git(repository, "commit", "--quiet", "--no-verify", "--message", "change")


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    root = tmp_path / "répo with space"
    root.mkdir()
    git(root, "init", "--quiet", "--initial-branch=main")
    _ = write(root / "src/Old.kt", "val a = b!!\nval c = 1\n")
    commit(root)
    return root


def samples() -> list[tuple[str, bool, str]]:
    found: list[tuple[str, bool, str]] = []
    for path in sorted((LINT_ASSETS / "rule-tests").glob("*.yml")):
        document = cast("dict[str, object]", yaml.safe_load(path.read_text(encoding="utf-8")))
        for group, matches in (("valid", False), ("invalid", True)):
            found.extend(
                (str(document["id"]), matches, source)
                for source in cast("list[str]", document[group])
            )
    return found


@pytest.mark.parametrize(("rule", "matches", "source"), samples())
def test_bundled_rule_samples(rule: str, *, matches: bool, source: str) -> None:
    rules = lint.load_rules(lint.RULES)
    report = lint.scan("Sample.kt", source, rules, lint.AllLines())
    assert report.unparsed == ()
    assert (rule in {finding.rule for finding in report.findings}) is matches


def test_every_rule_has_both_kinds_of_sample() -> None:
    covered = {(rule, matches) for rule, matches, _ in samples()}
    rules = [rule.id for rule in lint.load_rules(lint.RULES)]
    assert covered == {(rule, matches) for rule in rules for matches in (True, False)}


def test_command_runs_from_another_directory(tmp_path: Path) -> None:
    source = write(tmp_path / "a $(b) ü.kt", "val a = b as? Foo\n")
    command = ["uv", "run", "--quiet", "--locked", "--script", str(SCRIPT), source.name]
    clean = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, check=False)
    assert (clean.returncode, json.loads(clean.stdout)["type"]) == (0, "CLEAN")


def test_finding_sits_at_the_operator(tmp_path: Path, capsys: Capture) -> None:
    text = "val a = b {\n  1\n}!!\nval c = d as? E\nval f = g\n  as H\n"
    source = write(tmp_path / "A.kts", text)
    code, evidence = run(capsys, source)
    assert (code, evidence["type"]) == (1, "FINDINGS")
    assert rows(evidence, "findings", "rule", "line") == [
        ("not-null-assert", 3),
        ("unchecked-as", 6),
    ]
    assert evidence["counts"] == {"not-null-assert": 1, "unchecked-as": 1}


def test_directory_without_kotlin_is_not_clean(tmp_path: Path, capsys: Capture) -> None:
    java = write(tmp_path / "A.java", "class A {}\n")
    for argument in (tmp_path, java):
        code, evidence = run(capsys, argument)
        assert (code, evidence["type"]) == (2, "NO_KOTLIN_FILES")
        assert evidence["paths"] == [argument.as_posix()]
    _ = write(tmp_path / "nested/A.kt", "class A\n")
    assert run(capsys, tmp_path)[0] == 0


@pytest.mark.parametrize(
    "source",
    [
        "val a = \n",
        "val a = b!!\nfun f() { g( }\n",
        # The parser inserts a missing token here and reports no ERROR node.
        "fun <T f() = 1\n",
        # Kotlin 2.2 accepts this context parameter. The pinned grammar does not.
        "class A {\n  context(_: S)\n  private fun f() = 1\n}\n",
    ],
)
def test_unparsed_source_is_neither_clean_nor_findings(
    tmp_path: Path, capsys: Capture, source: str
) -> None:
    code, evidence = run(capsys, write(tmp_path / "A.kt", source))
    assert (code, evidence["type"]) == (2, "UNPARSED_SOURCE")
    assert len(rows(evidence, "unparsed", "line")) == 1
    assert len(rows(evidence, "findings", "rule")) == source.count("!!")


def test_adjacent_comments_and_an_empty_file_are_parsed(tmp_path: Path, capsys: Capture) -> None:
    _ = write(tmp_path / "A.kt", "class A\n/** a */\n// b\nclass B\n")
    _ = write(tmp_path / "Empty.kt", "")
    code, evidence = run(capsys, tmp_path)
    assert (code, evidence["type"], evidence["files"]) == (0, "CLEAN", 2)


def test_unreadable_and_missing_input(tmp_path: Path, capsys: Capture) -> None:
    source = tmp_path / "A.kt"
    code, evidence = run(capsys, source)
    assert (code, evidence["type"]) == (2, "MISSING_INPUT")
    _ = source.write_bytes(b'val a = "\xff"\n')
    code, evidence = run(capsys, source)
    assert (code, evidence["type"]) == (2, "UNREADABLE_SOURCE")
    _ = source.write_bytes(b"\xef\xbb\xbfval a = 1\r\n")
    assert run(capsys, source)[0] == 0


def test_invalid_arguments(capsys: Capture) -> None:
    code, evidence = run(capsys, "--unknown")
    assert (code, evidence["type"]) == (2, "INVALID_ARGUMENTS")


VALID_RULE = """\
id: no-todo
language: Kotlin
severity: warning
message: Finish the work.
rule:
  pattern: TODO()
"""


def test_project_rules_replace_the_bundled_rules(tmp_path: Path, capsys: Capture) -> None:
    _ = write(tmp_path / "rules/no-todo.yml", VALID_RULE)
    source = write(tmp_path / "A.kt", "val a = b!!\nval c = TODO()\n")
    _, evidence = run(capsys, "--rules", tmp_path / "rules", source)
    assert evidence["counts"] == {"no-todo": 1}


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("pattern: TODO()", "kind: no_such_kind"),
        ("pattern: TODO()", "patern: TODO()"),
        ("pattern: TODO()", "regex: '['"),
        ("id: no-todo", "id: 7"),
        ("language: Kotlin", "language: Java"),
        ("severity: warning", "severity: 'off'"),
        ("message: Finish the work.", "files: ['src/**']\nmessage: Finish the work."),
        ("message: Finish the work.", "message: ''"),
        ("rule:\n  pattern: TODO()\n", "rule: TODO()\n"),
        (VALID_RULE, "- one\n"),
        (VALID_RULE, "id: [\n"),
    ],
)
def test_invalid_rules(tmp_path: Path, capsys: Capture, old: str, new: str) -> None:
    changed = VALID_RULE.replace(old, new)
    assert changed != VALID_RULE
    _ = write(tmp_path / "rules/no-todo.yml", changed)
    source = write(tmp_path / "A.kt", "val a = 1\n")
    code, evidence = run(capsys, "--rules", tmp_path / "rules", source)
    assert (code, evidence["type"]) == (2, "INVALID_RULES")


def test_absent_empty_and_repeated_rules(tmp_path: Path, capsys: Capture) -> None:
    source, rules = write(tmp_path / "A.kt", "val a = 1\n"), tmp_path / "rules"
    assert run(capsys, "--rules", rules, source)[1]["type"] == "INVALID_RULES"
    rules.mkdir()
    assert run(capsys, "--rules", rules, source)[1]["type"] == "INVALID_RULES"
    _ = write(rules / "one.yml", VALID_RULE)
    assert run(capsys, "--rules", rules, source)[1]["type"] == "CLEAN"
    _ = write(rules / "two.yaml", VALID_RULE)
    assert run(capsys, "--rules", rules, source)[1]["type"] == "INVALID_RULES"


ALLOW = "// kotlin-syntax-lint: allow"


@pytest.mark.parametrize(
    "source",
    [
        f"val a = b!! {ALLOW} not-null-assert -- The SDK guarantees it.\n",
        f"{ALLOW} not-null-assert -- The SDK guarantees it.\nval a = b!!\n",
        f"{ALLOW} not-null-assert -- SDK.\n{ALLOW} unchecked-as -- SDK.\nval a = b!! as C\n",
    ],
)
def test_suppression_with_rule_and_reason(tmp_path: Path, capsys: Capture, source: str) -> None:
    code, evidence = run(capsys, write(tmp_path / "A.kt", source))
    assert (code, evidence["type"]) == (0, "CLEAN")
    assert len(rows(evidence, "suppressed", "reason")) == source.count(ALLOW)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (f"val a = 1 {ALLOW} not-null-assert -- SDK.\n", ["SUPPRESSION_UNUSED"]),
        (f"{ALLOW} unchecked-as -- SDK.\nval a = b!!\n", ["SUPPRESSION_UNUSED", "RULE"]),
        (f"{ALLOW} not-null-assert -- SDK.\n\nval a = b!!\n", ["SUPPRESSION_UNUSED", "RULE"]),
        (
            f"{ALLOW} not-null-assert -- SDK.\nval a = b!! {ALLOW} not-null-assert -- SDK.\n",
            ["SUPPRESSION_UNUSED"],
        ),
        (f"val a = b!! {ALLOW} not-null-assert\n", ["RULE", "SUPPRESSION_WITHOUT_REASON"]),
        (f"val a = b!! {ALLOW} not-null-assert -- \n", ["RULE", "SUPPRESSION_WITHOUT_REASON"]),
        (f"val a = b!! {ALLOW} not-null -- SDK.\n", ["RULE", "SUPPRESSION_UNKNOWN_RULE"]),
        (f"val a = b!! {ALLOW}\n", ["RULE", "SUPPRESSION_MALFORMED"]),
        (
            "val a = b!! /* kotlin-syntax-lint: allow not-null-assert -- SDK. */\n",
            ["RULE", "SUPPRESSION_MALFORMED"],
        ),
        (f'val a = "{ALLOW} not-null-assert -- SDK."\n', []),
        (f"/** Write `{ALLOW} RULE -- REASON`. */\nval a = 1\n", []),
    ],
)
def test_suppression_that_does_not_hold(
    tmp_path: Path, capsys: Capture, source: str, expected: list[str]
) -> None:
    code, evidence = run(capsys, write(tmp_path / "A.kt", source))
    assert code == int(bool(expected))
    assert [kind for (kind,) in rows(evidence, "findings", "kind")] == expected


def test_changed_since_reports_only_added_lines(repository: Path, capsys: Capture) -> None:
    git(repository, "switch", "--quiet", "--create", "topic")
    _ = write(repository / "src/Old.kt", "val a = b!!\nval c = 1\nval d = e as F\n")
    commit(repository)
    _ = write(repository / "src/Nëw file.kt", "val a = b!!\n")
    code, evidence = run(capsys, "--changed-since", "main", repository)
    assert (code, evidence["type"]) == (1, "FINDINGS")
    assert rows(evidence, "findings", "rule", "line") == [
        ("not-null-assert", 1),
        ("unchecked-as", 3),
    ]
    _, narrowed = run(capsys, "--changed-since", "main", repository / "src/Old.kt")
    assert narrowed["counts"] == {"unchecked-as": 1}
    _, everything = run(capsys, repository)
    assert everything["counts"] == {"not-null-assert": 2, "unchecked-as": 1}


def test_changed_since_uses_the_merge_base(repository: Path, capsys: Capture) -> None:
    git(repository, "branch", "topic")
    _ = write(repository / "src/Old.kt", "val c = 1\n")
    commit(repository)
    git(repository, "switch", "--quiet", "topic")
    assert run(capsys, "--changed-since", "main", repository)[1]["type"] == "NO_KOTLIN_FILES"


def test_rename_and_deletion_add_no_line(repository: Path, capsys: Capture) -> None:
    git(repository, "config", "diff.renames", "false")
    long = "val a = b!!\n" + "".join(f"val c{index} = {index}\n" for index in range(20))
    _ = write(repository / "src/Old.kt", long)
    commit(repository)
    git(repository, "mv", "src/Old.kt", "src/Moved.kt")
    _ = write(repository / "src/Moved.kt", long.replace("val c7 = 7\n", ""))
    code, evidence = run(capsys, "--changed-since", "HEAD", repository)
    assert (code, evidence["type"], evidence["files"]) == (0, "CLEAN", 1)
    _ = write(repository / "src/Moved.kt", long.replace("val c7 = 7", "val c7 = d!!"))
    assert rows(run(capsys, "--changed-since", "HEAD", repository)[1], "findings", "line") == [(9,)]


def test_rename_limit_does_not_turn_old_lines_into_new_ones(
    repository: Path, capsys: Capture
) -> None:
    git(repository, "config", "diff.renameLimit", "1")
    names = ("One", "Two", "Three")
    texts = {name: f"val {name} = b!!\nval c = 1\nval d = 2\nval e = 3\n" for name in names}
    for name, text in texts.items():
        _ = write(repository / f"src/{name}.kt", text)
    commit(repository)
    for name, text in texts.items():
        git(repository, "mv", f"src/{name}.kt", f"src/{name}Moved.kt")
        _ = write(repository / f"src/{name}Moved.kt", text + "val f = 4\n")
    _, evidence = run(capsys, "--changed-since", "HEAD", repository)
    assert (evidence["type"], evidence["files"]) == ("CLEAN", 3)


def test_user_git_configuration_does_not_hide_a_line(repository: Path, capsys: Capture) -> None:
    for name, value in (
        ("diff.external", "true"),
        ("diff.renames", "copies"),
        ("diff.interHunkContext", "9"),
        ("color.diff", "always"),
    ):
        git(repository, "config", name, value)
    _ = write(repository / ".gitattributes", "*.kt -diff\n")
    _ = write(repository / "src/Old.kt", "val z = 0\nval a = b!!\nval c = d!!\n")
    _ = write(repository / "src/Copy.kt", "val a = b!!\nval c = 1\n")
    git(repository, "add", "src/Copy.kt")
    _, evidence = run(capsys, "--changed-since", "HEAD", repository / "src")
    assert rows(evidence, "findings", "path", "line") == [
        ((repository / "src/Copy.kt").as_posix(), 1),
        ((repository / "src/Old.kt").as_posix(), 3),
    ]


def test_file_name_is_not_a_glob(repository: Path, capsys: Capture) -> None:
    _ = write(repository / "src/[O]ld.kt", "val a = b!!\n")
    commit(repository)
    _ = write(repository / "src/[O]ld.kt", "val a = b!!\nval c = 1\n")
    _ = write(repository / "src/Old.kt", "val a = d!!\nval c = 1\n")
    _, evidence = run(capsys, "--changed-since", "HEAD", repository)
    assert rows(evidence, "findings", "path") == [((repository / "src/Old.kt").as_posix(),)]


def test_ignored_files_and_nested_repositories(repository: Path, capsys: Capture) -> None:
    _ = write(repository / ".gitignore", "build/\n")
    _ = write(repository / "build/Generated.kt", "val a = b as C\n")
    nested = repository / "nested"
    nested.mkdir()
    git(nested, "init", "--quiet")
    _ = write(nested / "Inner.kt", "val a = b as C\n")
    _, evidence = run(capsys, repository)
    assert evidence["counts"] == {"not-null-assert": 1, "unchecked-as": 1}


def test_git_failure(tmp_path: Path, repository: Path, capsys: Capture) -> None:
    code, evidence = run(capsys, "--changed-since", "no-such-revision", repository)
    assert (code, evidence["type"]) == (2, "GIT_FAILED")
    outside = write(tmp_path / "plain/A.kt", "val a = 1\n")
    code, evidence = run(capsys, "--changed-since", "HEAD", outside)
    assert (code, evidence["type"]) == (2, "GIT_FAILED")
    code, evidence = run(capsys, "--changed-since", "HEAD", repository, outside)
    assert (code, evidence["type"]) == (2, "GIT_FAILED")


def test_absent_git_is_a_named_failure(
    repository: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", "")
    code, evidence = run(capsys, repository)
    assert (code, evidence["type"]) == (2, "GIT_FAILED")


def test_hook_environment_does_not_redirect_git(
    repository: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_DIR", ".git")
    monkeypatch.setenv("GIT_INDEX_FILE", ".git/index")
    assert run(capsys, repository / "src")[1]["type"] == "FINDINGS"


def test_every_named_input_must_hold_kotlin(repository: Path, capsys: Capture) -> None:
    source, java = repository / "src/Old.kt", write(repository / "B.java", "class B {}\n")
    empty = repository / "empty"
    empty.mkdir()
    for options in ((), ("--changed-since", "HEAD")):
        code, evidence = run(capsys, *options, source, empty, java)
        assert (code, evidence["type"]) == (2, "NO_KOTLIN_FILES")
        assert evidence["paths"] == [empty.as_posix(), java.as_posix()]


def test_unchanged_kotlin_input_does_not_hide_a_changed_one(
    repository: Path, capsys: Capture
) -> None:
    _ = write(repository / "other/New.kt", "val a = b!!\n")
    arguments = ("--changed-since", "HEAD", repository / "src", repository / "other")
    assert run(capsys, *arguments)[1]["counts"] == {"not-null-assert": 1}


UNREAD = "warning: could not open directory 'noread/': Permission denied\n"


@pytest.mark.parametrize("command", ["ls-files", "diff"])
@pytest.mark.parametrize("options", [(), ("--changed-since", "HEAD")])
def test_git_warning_means_that_source_was_not_read(
    repository: Path,
    capsys: Capture,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    options: tuple[str, ...],
) -> None:
    """Git 2 warns about an unreadable directory, omits its files, and exits 0."""
    real: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run

    def warn(arguments: list[str], **settings: object) -> subprocess.CompletedProcess[bytes]:
        result = real(arguments, **settings)
        return subprocess.CompletedProcess(
            arguments, 0, result.stdout, UNREAD.encode() if command in arguments else b""
        )

    _ = write(repository / "src/Old.kt", "val a = 1\n")
    assert run(capsys, *options, repository)[0] == 0
    monkeypatch.setattr(subprocess, "run", warn)
    code, evidence = run(capsys, *options, repository)
    if command == "diff" and not options:
        assert code == 0
        return
    assert (code, evidence["type"]) == (2, "UNREADABLE_SOURCE")
    assert "noread" in str(evidence["detail"])


def test_line_ending_conversion_is_not_an_unread_file(repository: Path, capsys: Capture) -> None:
    git(repository, "config", "core.autocrlf", "true")
    git(repository, "config", "core.safecrlf", "warn")
    _ = write(repository / "src/Old.kt", "val a = b!!\nval c = 2\n")
    assert run(capsys, "--changed-since", "HEAD", repository)[1]["type"] == "CLEAN"


@pytest.mark.parametrize("options", [(), ("--changed-since", "HEAD")])
def test_link_out_of_the_scanned_tree(
    tmp_path: Path, repository: Path, capsys: Capture, options: tuple[str, ...]
) -> None:
    outside = tmp_path / "outside"
    _ = write(outside / "deep/notes.txt", "no Kotlin\n")
    _ = write(repository / "src/Old.kt", "val a = 1\n")
    (repository / "linked").symlink_to(outside, target_is_directory=True)
    (repository / "inside").symlink_to(repository / "src", target_is_directory=True)
    (repository / "Broken.kt").symlink_to(tmp_path / "absent.kt")
    code, evidence = run(capsys, *options, repository)
    assert (code, evidence["type"], evidence["files"]) == (0, "CLEAN", 1)
    source = write(outside / "deep/B.kt", "val a = b!!\n")
    code, evidence = run(capsys, *options, repository)
    assert (code, evidence["type"]) == (2, "UNREADABLE_SOURCE")
    assert "linked" in str(evidence["detail"])
    (repository / "linked").unlink()
    (repository / "Linked.kt").symlink_to(source)
    assert run(capsys, *options, repository)[1]["type"] == "UNREADABLE_SOURCE"


def test_link_outside_git_and_named_target(tmp_path: Path, capsys: Capture) -> None:
    shared, tree = tmp_path / "shared", tmp_path / "tree"
    _ = write(shared / "B.kt", "val a = b!!\n")
    _ = write(tree / "A.kt", "val a = 1\n")
    (tree / "link").symlink_to(shared, target_is_directory=True)
    assert run(capsys, tree)[1]["type"] == "UNREADABLE_SOURCE"
    for arguments in ((tree, shared), (tree / "link",)):
        assert run(capsys, *arguments)[1]["counts"] == {"not-null-assert": 1}


def test_unchanged_link_does_not_block_a_change(
    tmp_path: Path, repository: Path, capsys: Capture
) -> None:
    _ = write(tmp_path / "outside/B.kt", "val a = b!!\n")
    (repository / "linked").symlink_to(tmp_path / "outside", target_is_directory=True)
    commit(repository)
    _ = write(repository / "src/New.kt", "val a = 1\n")
    assert run(capsys, "--changed-since", "HEAD", repository)[1]["type"] == "CLEAN"


def test_unreadable_tracked_file_is_named(
    repository: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = Path.stat

    def refuse(path: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if path.name == "Old.kt":
            raise PermissionError(13, "Permission denied", str(path))
        return real(path, follow_symlinks=follow_symlinks)

    _ = write(repository / "src/New.kt", "val a = 1\n")
    (repository / "src/Old.kt").unlink()
    assert run(capsys, "--changed-since", "HEAD", repository)[1]["type"] == "CLEAN"
    monkeypatch.setattr(Path, "stat", refuse)
    # Git reports an inaccessible tracked file as deleted, without a warning.
    for options in ((), ("--changed-since", "HEAD")):
        code, evidence = run(capsys, *options, repository)
        assert (code, evidence["type"]) == (2, "UNREADABLE_SOURCE")


def test_untracked_nested_repository_is_a_change(repository: Path, capsys: Capture) -> None:
    nested = repository / "nested"
    nested.mkdir()
    git(nested, "init", "--quiet")
    _ = write(nested / "Inner.kt", "val a = b as C\n")
    _, evidence = run(capsys, "--changed-since", "HEAD", repository)
    assert evidence["counts"] == {"unchecked-as": 1}


@pytest.mark.parametrize("text", ["val a = 1 // c\rval b = c!!\n", "val a = 1\r\r\nval b = 1\r\n"])
def test_lone_carriage_return_is_refused(tmp_path: Path, capsys: Capture, text: str) -> None:
    source = tmp_path / "A.kt"
    _ = source.write_bytes(text.encode())
    code, evidence = run(capsys, source)
    assert (code, evidence["type"]) == (2, "UNREADABLE_SOURCE")
    assert "line 1" in str(evidence["detail"])


def test_qualified_name_is_reported_at_its_own_line(tmp_path: Path, capsys: Capture) -> None:
    text = "val a = kotlinx.coroutines\n  // why\n  .GlobalScope\n"
    _, evidence = run(capsys, write(tmp_path / "A.kt", text))
    assert rows(evidence, "findings", "rule", "line") == [("global-scope", 3)]
