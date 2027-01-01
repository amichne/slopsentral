"""`tools/generated.py` proves that `.gitattributes` names exactly what each generator writes.

The proof cases run real Git on a private repository with scripted generators, since the facts
under test are Git attributes, worktree status, commit trailers, and file times.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tools.generated import (
    RECORDED,
    Artifact,
    AttributeViolation,
    Discrepancy,
    Disproven,
    Finding,
    Generator,
    GitFailed,
    Lack,
    NoPublication,
    Proven,
    Publication,
    ToolMissing,
    UnknownProjectors,
    Violation,
    Written,
    classify,
    describe,
    execute,
    generator,
    inventory,
    main,
    prove,
    publication,
    read_inventory,
    replay,
    scratch,
)

ROOT = Path(__file__).resolve().parents[2]
NAMES = frozenset({*(artifact.value for artifact in Artifact), RECORDED})
PUBLISHED = (".agents/plugins/", ".github/plugin/")
PKL_PROJECTOR = "tools/project_marketplaces.py"
XCHG_PROJECTOR = "tools/xchg_project.py"
FIXTURE = "tools/tests/fixtures/projection-v1/"


def triples(*rows: tuple[str, str, str]) -> bytes:
    return b"".join(f"{path}\0{attribute}\0{value}\0".encode() for path, attribute, value in rows)


# --- Attributes ---------------------------------------------------------------------------------


def test_a_marked_file_belongs_to_its_generator() -> None:
    found = inventory(
        triples(
            ("a.md", "linguist-generated", "set"),
            ("a.md", "generator", "docs"),
            ("b.md", "linguist-generated", "true"),
            ("b.md", "generator", "docs"),
            ("c.md", "linguist-generated", "unspecified"),
            ("c.md", "generator", "unspecified"),
            ("d.lock", "linguist-generated", "set"),
            ("d.lock", "generator", RECORDED),
        ),
        frozenset({"docs", RECORDED}),
    )
    assert found.outputs["docs"] == frozenset({"a.md", "b.md"})
    assert found.outputs[RECORDED] == frozenset({"d.lock"})
    assert found.violations == ()


def test_every_inconsistent_attribute_is_a_named_violation() -> None:
    found = inventory(
        triples(
            ("mark-only", "linguist-generated", "true"),
            ("mark-only", "generator", "unspecified"),
            ("owner-only", "linguist-generated", "unspecified"),
            ("owner-only", "generator", "docs"),
            ("turned-off", "linguist-generated", "false"),
            ("turned-off", "generator", "docs"),
            ("unknown", "linguist-generated", "set"),
            ("unknown", "generator", "tools/project_marketplaces.py"),
            ("odd", "linguist-generated", "maybe"),
            ("odd", "generator", "docs"),
        ),
        frozenset({"docs", RECORDED}),
    )
    assert found.violations == (
        AttributeViolation(Violation.NO_GENERATOR, "mark-only", ""),
        AttributeViolation(Violation.UNREADABLE_MARK, "odd", "maybe"),
        AttributeViolation(Violation.NOT_MARKED, "owner-only", "docs"),
        AttributeViolation(Violation.NOT_MARKED, "turned-off", "docs"),
        AttributeViolation(Violation.UNKNOWN_GENERATOR, "unknown", "tools/project_marketplaces.py"),
    )
    assert found.outputs["docs"] == frozenset()


def test_writing_in_place_runs_only_the_write_commands(tmp_path: Path) -> None:
    ran: list[tuple[tuple[str, ...], Path]] = []

    def record(command: tuple[str, ...], *, cwd: Path) -> int:
        ran.append((command, cwd))
        return 0

    assert main(["--write", "catalogs", "xchg-shadow"], root=tmp_path, executor=record) == 0
    expected = (*generator(Artifact.CATALOGS).write, *generator(Artifact.XCHG_SHADOW).write)
    assert ran == [(command, tmp_path) for command in expected]
    assert not any("npm" in command for command, _ in ran)


def test_an_unknown_artifact_name_is_rejected_on_the_command_line() -> None:
    with pytest.raises(SystemExit) as raised:
        _ = main(["--write", "project_marketplaces"])
    assert raised.value.code == 2


# --- Classification -----------------------------------------------------------------------------


def test_each_status_maps_to_its_finding() -> None:
    status = b" M owned\0 M other\0 D owned-gone\0 D other-gone\0?? new\0 T owned-link\0XY odd\0"
    outputs = frozenset({"owned", "owned-gone", "owned-link", "current"})
    found = classify(status, frozenset({"touched", "other"}), outputs)
    assert found == (
        Discrepancy(Finding.STALE, "owned"),
        Discrepancy(Finding.WROTE_UNATTRIBUTED, "other"),
        Discrepancy(Finding.NOT_WRITTEN, "owned-gone"),
        Discrepancy(Finding.DELETED_UNATTRIBUTED, "other-gone"),
        Discrepancy(Finding.CREATED_UNTRACKED, "new"),
        Discrepancy(Finding.STALE, "owned-link"),
        Discrepancy(Finding.UNRECOGNIZED_STATUS, "'XY' odd"),
        Discrepancy(Finding.WROTE_UNATTRIBUTED, "touched"),
    )


# --- The repository -----------------------------------------------------------------------------


@pytest.mark.parametrize("artifact", list(Artifact))
def test_every_artifact_names_existing_sources_and_scripts(artifact: Artifact) -> None:
    selected = generator(artifact)
    assert selected.sources
    for source in selected.sources:
        assert (ROOT / source).exists(), source
    scripts = [
        part
        for command in (*selected.prepare, *selected.write)
        for part in command
        if part.endswith((".py", ".mjs"))
    ]
    assert scripts
    for script in scripts:
        assert (ROOT / script).is_file(), script


def test_the_repository_attributes_are_consistent_and_every_artifact_has_outputs() -> None:
    found = read_inventory(ROOT, NAMES)
    assert not isinstance(found, GitFailed), found
    assert found.violations == ()
    for artifact in Artifact:
        assert found.outputs[artifact.value], f"{artifact.value} has no attributed outputs"


def test_every_tracked_file_has_its_intended_owner() -> None:
    found = read_inventory(ROOT, NAMES)
    assert not isinstance(found, GitFailed), found
    owner = {path: name for name, paths in found.outputs.items() for path in paths}
    tracked = subprocess.run(
        ("git", "ls-files", "-z"), cwd=ROOT, capture_output=True, check=True
    ).stdout.decode()
    for path in filter(None, tracked.split("\0")):
        if path.startswith(PUBLISHED):
            expected: str | None = Artifact.MARKETPLACES.value
        elif path.startswith("docs/public/"):
            expected = Artifact.DOCS_SITE.value
        elif path.endswith((".lock", "package-lock.json")) or path.startswith(FIXTURE):
            expected = RECORDED
        else:
            expected = {
                ".claude-plugin/marketplace.json": Artifact.CATALOGS.value,
                "source/CATALOG.md": Artifact.CATALOGS.value,
                "source/INSTALLATION.md": Artifact.CATALOGS.value,
                "docs/GLOSSARY.md": Artifact.GLOSSARY.value,
                "tools/governs-grammar.json": Artifact.GOVERNS_GRAMMAR.value,
                "tools/xchg-shadow.json": Artifact.XCHG_SHADOW.value,
            }.get(path)
        assert owner.get(path) == expected, path


def test_every_recorded_lock_outside_the_trees_is_a_tool_written_capture() -> None:
    found = read_inventory(ROOT, NAMES)
    assert not isinstance(found, GitFailed), found
    for path in found.outputs[RECORDED]:
        if not path.endswith(".lock") or path == "knowledge.lock":
            continue
        header = (ROOT / path).read_text().splitlines()[0]
        assert header == "version = 1", path


# --- Publication --------------------------------------------------------------------------------


class Repository:
    def __init__(self, root: Path) -> None:
        self.root: Path = root

    def git(self, *arguments: str) -> str:
        result = subprocess.run(
            ("git", *arguments), cwd=self.root, capture_output=True, text=True, check=False
        )
        assert result.returncode == 0, result.stderr
        return result.stdout.strip()

    def commit(self, message: str, files: dict[str, str]) -> str:
        for name, text in files.items():
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            _ = target.write_text(text)
        _ = self.git("add", ".")
        _ = self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repository:
    config = tmp_path / "gitconfig"
    _ = config.write_text("[user]\n\tname = Fixture\n\temail = fixture@example.invalid\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    root = tmp_path / "generated repo"
    root.mkdir()
    created = Repository(root)
    _ = created.git("init", "-q")
    return created


def published(source: str) -> str:
    return f"chore: publish main\n\nSource-Commit: {source}"


def test_the_last_publication_names_its_source_commit(repository: Repository) -> None:
    source = repository.commit("feat: author", {"README": "authored\n"})
    _ = repository.commit(published(source), {".agents/plugins/x.json": "{}\n"})
    _ = repository.commit("docs: later work", {"README": "changed\n"})
    assert publication(repository.root) == Publication(source)


def test_a_hand_edit_after_publication_still_replays_the_publication(
    repository: Repository,
) -> None:
    source = repository.commit("feat: author", {"README": "authored\n"})
    _ = repository.commit(published(source), {".github/plugin/x.json": "{}\n"})
    _ = repository.commit("fix: hand edit", {".github/plugin/x.json": '{"edited": 1}\n'})
    assert publication(repository.root) == Publication(source)


def test_a_tree_without_a_publication_is_named(repository: Repository) -> None:
    _ = repository.commit("feat: hand made", {".agents/plugins/x.json": "{}\n"})
    assert isinstance(publication(repository.root), NoPublication)


@pytest.mark.parametrize(
    ("declared", "codex", "copilot"),
    [
        pytest.param('("claude",)', PKL_PROJECTOR, PKL_PROJECTOR, id="before-both-moves"),
        pytest.param(
            '("claude", "github-copilot")', PKL_PROJECTOR, XCHG_PROJECTOR, id="copilot-moved"
        ),
        pytest.param(
            '("codex", "github-copilot", "amp", "claude")',
            XCHG_PROJECTOR,
            XCHG_PROJECTOR,
            id="codex-moved",
        ),
    ],
)
def test_the_replay_uses_the_projectors_of_the_source_commit(
    repository: Repository, declared: str, codex: str, copilot: str
) -> None:
    source = repository.commit(
        "feat: author", {"tools/xchg_project.py": f"XCHG_HARNESSES = {declared}\n"}
    )
    _ = repository.commit(published(source), {".agents/plugins/x.json": "{}\n"})
    # The current projector list differs from the one that published.
    _ = repository.commit("later", {"tools/xchg_project.py": "XCHG_HARNESSES = ()\n"})
    ran: dict[str, str] = {}

    def record(command: tuple[str, ...], *, cwd: Path) -> int:
        assert cwd != repository.root
        if "--harness" in command:
            harness = command[command.index("--harness") + 1]
            ran[harness] = command[command.index("--source") - 1]
            root = {"codex": ".agents/plugins", "github-copilot": ".github/plugin"}[harness]
            (Path(command[-1]) / root).mkdir(parents=True)
        return 0

    assert replay(repository.root, record) == Written(f"marketplaces from Source-Commit {source}")
    assert ran == {"codex": codex, "github-copilot": copilot}


def test_the_replay_ignores_a_variable_that_replaces_a_pin(
    repository: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = repository.commit(
        "feat: author", {"tools/xchg_project.py": 'XCHG_HARNESSES = ("github-copilot",)\n'}
    )
    _ = repository.commit(published(source), {".agents/plugins/x.json": "{}\n"})
    monkeypatch.setenv("PKL_BIN", "/unpinned/pkl")
    monkeypatch.setenv("XCHG_HOME", "/unpinned/xchg")
    monkeypatch.setenv("KEPT", "/unpinned/kept")
    seen: list[list[str]] = []

    def observe(command: tuple[str, ...], *, cwd: Path) -> int:
        if "--harness" in command:
            # Run the words before the toolchain with `env`, which prints what the toolchain gets.
            prefix = command[: command.index("python3")]
            printed = subprocess.run(
                [*prefix, "env"], cwd=cwd, capture_output=True, text=True, check=True
            )
            seen.append([line for line in printed.stdout.splitlines() if "=/unpinned/" in line])
            for root in PUBLISHED:
                (Path(command[-1]) / root).mkdir(parents=True)
        return 0

    assert isinstance(replay(repository.root, observe), Written)
    assert seen == [["KEPT=/unpinned/kept"]] * 2


@pytest.mark.parametrize(
    ("text", "lack"),
    [
        pytest.param(None, Lack.UNREADABLE, id="absent-file"),
        pytest.param("XCHG_HARNESSES = (", Lack.UNREADABLE, id="not-python"),
        pytest.param("OTHER = ('claude',)\n", Lack.NO_DECLARATION, id="no-assignment"),
        pytest.param("XCHG_HARNESSES = ['claude']\n", Lack.NOT_STRING_LITERALS, id="list"),
        pytest.param("XCHG_HARNESSES = ('claude')\n", Lack.NOT_STRING_LITERALS, id="string"),
        pytest.param("XCHG_HARNESSES = ('claude', 1)\n", Lack.NOT_STRING_LITERALS, id="number"),
        pytest.param("XCHG_HARNESSES = (*OTHER,)\n", Lack.NOT_STRING_LITERALS, id="unpacked"),
    ],
)
def test_a_source_commit_without_readable_projectors_is_a_named_failure(
    repository: Repository, text: str | None, lack: Lack
) -> None:
    files = {"README": "authored\n"} | ({} if text is None else {"tools/xchg_project.py": text})
    source = repository.commit("feat: author", files)
    _ = repository.commit(published(source), {".agents/plugins/x.json": "{}\n"})

    def refuse(command: tuple[str, ...], *, cwd: Path) -> int:
        pytest.fail(f"{command} ran in {cwd} without a known projector")

    outcome = replay(repository.root, refuse)
    assert isinstance(outcome, UnknownProjectors)
    assert outcome.lack is lack
    assert f"source commit {lack.value}: " in describe(outcome, {})


# --- Proof --------------------------------------------------------------------------------------

GENERATOR = """#!/bin/sh
# Writes the files named in $OUTPUTS, each with the text in $TEXT.
for path in $OUTPUTS; do mkdir -p "$(dirname "$path")"; printf '%s\\n' "$TEXT" > "$path"; done
"""


@pytest.fixture
def proved(repository: Repository) -> Repository:
    script = repository.root / "gen.sh"
    _ = script.write_text(GENERATOR)
    script.chmod(0o755)
    _ = repository.commit(
        "initial",
        {
            ".gitattributes": "/out/** linguist-generated generator=docs\n",
            "README": "authored\n",
            "out/a.txt": "v1\n",
            "out/b.txt": "v1\n",
        },
    )
    return repository


def writer(outputs: str, text: str = "v1", tools: tuple[str, ...] = ()) -> Generator:
    return Generator(
        ("src",), tools, (), (("env", f"OUTPUTS={outputs}", f"TEXT={text}", "./gen.sh"),)
    )


def proof(root: Path, selected: Generator) -> object:
    with scratch(root) as tree:
        assert isinstance(tree, Path), tree
        found = read_inventory(tree, frozenset({"docs"}))
        assert not isinstance(found, GitFailed), found
        return prove(tree, "docs", selected, found.outputs["docs"], execute)


def test_a_generator_that_writes_exactly_its_current_outputs_is_proven(
    proved: Repository,
) -> None:
    assert proof(proved.root, writer("out/a.txt out/b.txt")) == Proven("docs", 2)


def test_changed_bytes_are_stale(proved: Repository) -> None:
    assert proof(proved.root, writer("out/a.txt out/b.txt", "v2")) == Disproven(
        "docs",
        (Discrepancy(Finding.STALE, "out/a.txt"), Discrepancy(Finding.STALE, "out/b.txt")),
    )


def test_a_stale_report_shows_the_byte_diff(proved: Repository) -> None:
    outcome = proof(proved.root, writer("out/a.txt out/b.txt", "v2"))
    assert isinstance(outcome, Disproven)
    lines = describe(outcome, {"docs": writer("out/a.txt out/b.txt")}).splitlines()
    assert "  STALE out/a.txt" in lines
    assert "    -v1" in lines
    assert "    +v2" in lines


def test_an_attributed_file_the_generator_does_not_write_is_reported(proved: Repository) -> None:
    assert proof(proved.root, writer("out/a.txt")) == Disproven(
        "docs", (Discrepancy(Finding.NOT_WRITTEN, "out/b.txt"),)
    )


def test_rewriting_an_unattributed_file_is_reported_even_with_identical_bytes(
    proved: Repository,
) -> None:
    _ = proved.commit("readme matches the generator text", {"README": "v1\n"})
    assert proof(proved.root, writer("out/a.txt out/b.txt README")) == Disproven(
        "docs", (Discrepancy(Finding.WROTE_UNATTRIBUTED, "README"),)
    )


def test_a_new_untracked_output_is_reported(proved: Repository) -> None:
    assert proof(proved.root, writer("out/a.txt out/b.txt extra/c.txt")) == Disproven(
        "docs", (Discrepancy(Finding.CREATED_UNTRACKED, "extra/c.txt"),)
    )


def test_a_missing_tool_is_named_before_the_generator_runs(proved: Repository) -> None:
    selected = writer("out/a.txt out/b.txt", tools=("slopsentral-no-such-tool",))
    assert proof(proved.root, selected) == ToolMissing("docs", "slopsentral-no-such-tool")


def test_the_proof_sees_uncommitted_changes_and_leaves_the_checkout_alone(
    proved: Repository,
) -> None:
    attributes = "/out/a.txt linguist-generated generator=docs\n"
    _ = (proved.root / ".gitattributes").write_text(attributes)
    assert proof(proved.root, writer("out/a.txt out/b.txt")) == Disproven(
        "docs", (Discrepancy(Finding.WROTE_UNATTRIBUTED, "out/b.txt"),)
    )
    assert (proved.root / "out/b.txt").read_text() == "v1\n"
    assert (proved.root / ".gitattributes").read_text() == attributes
