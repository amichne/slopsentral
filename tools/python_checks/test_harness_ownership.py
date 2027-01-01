"""Exactly one projector publishes each harness, and each authored command runs that one."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import pytest
import verify_marketplaces
import xchg_project
import yaml
from projection.materialize import TREES
from xchg_ir import HOSTS
from xchg_project import XCHG_HARNESSES, HarnessOwnerError, Projector, projector_of

from tools.generated import RECORDED, Artifact, GitFailed, read_inventory

from .decoded import table, tables
from .sources import is_array, is_table

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/publish-harnesses.yml"
VALIDATION = ROOT / ".github/workflows/validate-source.yml"
# The files that GitHub runs, as Git path patterns.
ACTIONS = (
    ".github/workflows/*.yml",
    ".github/workflows/*.yaml",
    ".github/actions/*.yml",
    ".github/actions/*.yaml",
)
PROFILES = ROOT / "source/profiles"
# The projector runs that each kind of authored file holds today, at least.
FLOORS = {".json": 18, ".md": 26, ".yml": 1}
SCRIPTS = {Path(projector).name: projector for projector in Projector}
SCRIPT = re.compile("|".join(map(re.escape, SCRIPTS)))
FENCED = re.compile(r"^[ \t]*(`{3,}|~{3,})[^\n]*\n(.*?)^[ \t]*\1", re.MULTILINE | re.DOTALL)
# An instruction can name every harness of one projector with a placeholder.
PLACEHOLDERS = {"<pkl-host>": tuple(TREES), "<xchg-host>": XCHG_HARNESSES}
# Records its arguments in place of a projection.
STUB = """#!/bin/sh
printf '%s\\n' "$@" > "$CALLED"
"""


def publication() -> dict[str, object]:
    return table(table(table(yaml.safe_load(WORKFLOW.read_text()))["jobs"])["publish"])


def published() -> list[str]:
    """The harnesses in the publication matrix."""
    matrix = table(table(publication()["strategy"])["matrix"])
    return [str(entry["harness"]) for entry in tables(matrix["include"])]


def matrix_script() -> str:
    """The script of the projection step, which serves every harness of the matrix."""
    steps = [step for step in tables(publication()["steps"]) if step.get("id") == "projection"]
    assert len(steps) == 1
    return str(steps[0]["run"])


def projection(harness: str) -> str:
    """The script of the projection step, with the harness that GitHub writes into it."""
    return matrix_script().replace("${{ matrix.harness }}", harness)


def project(harness: str, tmp_path: Path) -> tuple[int, list[str]]:
    """Run the projection step with a recorded `python3`; return its status and that call."""
    stub = tmp_path / "bin/python3"
    stub.parent.mkdir()
    _ = stub.write_text(STUB)
    stub.chmod(0o755)
    called = tmp_path / "called"
    environment = {
        "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}",
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "CALLED": str(called),
    }
    # GitHub runs a step without a `shell` key through `bash -e`.
    result = subprocess.run(
        ["bash", "-e", "-c", projection(harness)], env=environment, capture_output=True, check=False
    )
    return result.returncode, called.read_text().splitlines() if called.is_file() else []


def test_every_harness_has_exactly_one_projector() -> None:
    assert sorted([*XCHG_HARNESSES, *TREES]) == sorted(HOSTS)
    assert {harness: projector_of(harness) for harness in HOSTS} == {
        **dict.fromkeys(TREES, Projector.NATIVE),
        **dict.fromkeys(XCHG_HARNESSES, Projector.XCHG),
    }


def test_a_harness_that_no_projector_lists_is_a_named_failure() -> None:
    with pytest.raises(HarnessOwnerError, match=r"^HARNESS_WITHOUT_PROJECTOR: unknown$"):
        _ = projector_of("unknown")


def test_a_harness_that_both_projectors_list_is_a_named_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(xchg_project, "XCHG_HARNESSES", ("pi",))
    with pytest.raises(HarnessOwnerError, match=r"^HARNESS_WITH_TWO_PROJECTORS: pi$"):
        _ = projector_of("pi")


@pytest.mark.parametrize(
    ("xchg", "native"),
    [
        pytest.param(XCHG_HARNESSES, tuple(TREES), id="current"),
        pytest.param(("claude", "codex"), ("github-copilot", "amp", "pi"), id="exchanged"),
    ],
)
def test_the_marketplace_verification_follows_the_projector_lists(
    xchg: tuple[str, ...],
    native: tuple[str, ...],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(xchg_project, "XCHG_HARNESSES", xchg)
    monkeypatch.setattr(xchg_project, "TREES", dict.fromkeys(native, "tree"))
    called = tmp_path / "called"
    for name, text in {
        "python3": """#!/bin/sh\necho "$5 $1" >> "$CALLED"\n""",
        "node": "#!/bin/sh\n",
    }.items():
        stub = tmp_path / name
        _ = stub.write_text(text)
        stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("CALLED", str(called))
    monkeypatch.setattr(sys, "argv", ["verify_marketplaces.py"])
    assert verify_marketplaces.main() == 0
    assert dict(line.split() for line in called.read_text().splitlines()) == {
        harness: "tools/xchg_project.py" if harness in xchg else "tools/project_marketplaces.py"
        for harness in ("codex", "github-copilot", "amp")
    }


def test_the_marketplace_verification_names_a_harness_without_a_projector(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The run ends before it projects a harness or creates the retained directory."""
    monkeypatch.setattr(xchg_project, "XCHG_HARNESSES", ("codex", "github-copilot"))
    monkeypatch.setenv("PATH", str(tmp_path))
    out = tmp_path / "retained"
    monkeypatch.setattr(sys, "argv", ["verify_marketplaces.py", "--out", str(out)])
    with pytest.raises(SystemExit) as stopped:
        _ = verify_marketplaces.main()
    assert stopped.value.code == 1
    assert capfd.readouterr() == ("", "HARNESS_WITHOUT_PROJECTOR: amp\n")
    assert not out.exists()


def test_the_shadow_baseline_names_the_native_harnesses() -> None:
    baseline = table(json.loads((ROOT / "tools/xchg-shadow.json").read_bytes()))
    assert baseline.keys() == TREES.keys()


@pytest.mark.parametrize("harness", published())
def test_the_workflow_publishes_through_the_projector_of_the_harness(
    harness: str, tmp_path: Path
) -> None:
    out = str(tmp_path / f"projected-{harness}")
    assert project(harness, tmp_path) == (
        0,
        [projector_of(harness), "--source", ".", "--harness", harness, "--out", out],
    )


def test_the_workflow_rejects_a_harness_without_a_projector(tmp_path: Path) -> None:
    status, called = project("unknown", tmp_path)
    assert (status != 0, called) == (True, [])


class CommandError(Exception):
    """A command names a projector but does not run the one that publishes its harness."""


@dataclass(frozen=True)
class Invocation:
    """One run of a projector for one known harness."""

    projector: Projector
    harness: str


def invocations(command: str) -> list[Invocation]:
    """Every projector run in one shell command; a script name that is not a run is an error."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|")
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError as error:
        message = f"UNREADABLE_COMMAND: {error}"
        raise CommandError(message) from error
    segments: list[list[str]] = [[]]
    for word in words:
        if set(word) <= set(";&|"):
            segments.append([])
        else:
            segments[-1].append(word)
    found = [
        Invocation(SCRIPTS[Path(word).name], harness_in(segment))
        for segment in segments
        for word in segment
        if Path(word).name in SCRIPTS
    ]
    if len(found) != len(SCRIPT.findall(command)):
        message = "UNREADABLE_COMMAND: a projector name is inside another word"
        raise CommandError(message)
    return found


def harness_in(words: list[str]) -> str:
    named = [value for option, value in pairwise(words) if option == "--harness"]
    if len(named) != 1:
        message = f"NO_SINGLE_HARNESS: the projector command has {len(named)} --harness values"
        raise CommandError(message)
    if named[0] not in HOSTS:
        message = f"UNKNOWN_HARNESS: {named[0]}"
        raise CommandError(message)
    return named[0]


def checked(command: str) -> list[Invocation]:
    """The projector runs in `command`, each through the projector that publishes its harness."""
    found = invocations(command)
    for run in found:
        owner = projector_of(run.harness)
        if run.projector is not owner:
            message = f"WRONG_PROJECTOR: {owner} publishes {run.harness}; found {run.projector}"
            raise CommandError(message)
    return found


def strings(value: object) -> list[str]:
    """Every string value in decoded JSON."""
    if isinstance(value, str):
        return [value]
    if is_table(value):
        return [text for item in value.values() for text in strings(item)]
    if is_array(value):
        return [text for item in value for text in strings(item)]
    return []


def expanded(line: str) -> list[str]:
    """The line once for each harness that its placeholder stands for."""
    for placeholder, harnesses in PLACEHOLDERS.items():
        if placeholder in line:
            return [line.replace(placeholder, harness) for harness in harnesses]
    return [line]


def script_lines(script: str) -> list[str]:
    """The lines of a shell script, with each continued line joined to the next one."""
    return script.replace("\\\n", " ").splitlines()


def workflow_lines(text: str) -> list[str]:
    """Every line of the values that a workflow or a composite action runs with.

    A value outside a `run` script is read too, so a projector in a variable is an error.
    `test_the_workflow_publishes_through_the_projector_of_the_harness` runs the matrix script
    for each harness, so that one script is left to it.
    """
    document = table(yaml.safe_load(text))
    values = strings([document.get(section) for section in ("env", "jobs", "runs")])
    executed = matrix_script()
    return [line for value in values if value != executed for line in script_lines(value)]


def commands(path: Path) -> list[str]:
    """The machine-readable commands of an authored file that name a projector."""
    text = path.read_text()
    if SCRIPT.search(text) is None:
        return []
    match path.suffix:
        case ".json" if path.parent == PROFILES:
            validation = table(table(json.loads(text))["validation"])
            found = strings(validation["commands"])
        case ".json":
            # A string without a space is a path, such as an entry in a list of files.
            found = [value for value in strings(json.loads(text)) if " " in value]
        case ".md":
            blocks = [script_lines(match[2]) for match in FENCED.finditer(text)]
            found = [command for block in blocks for line in block for command in expanded(line)]
        case ".yml" | ".yaml":
            found = workflow_lines(text)
        case suffix:
            message = f"UNREAD_FILE_KIND: {suffix}"
            raise CommandError(message)
    return [command for command in found if SCRIPT.search(command)]


def authored() -> list[Path]:
    """The JSON, Markdown, workflow, and action files that Git tracks and no tool writes."""
    found = read_inventory(ROOT, frozenset({*(artifact.value for artifact in Artifact), RECORDED}))
    assert not isinstance(found, GitFailed), found
    generated = frozenset[str]().union(*found.outputs.values())
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.json", "*.md", *ACTIONS],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    names = [name for name in listed.stdout.decode().split("\0") if name]
    return [ROOT / name for name in names if name not in generated and (ROOT / name).is_file()]


def test_every_authored_command_runs_the_projector_of_its_harness() -> None:
    wrong: list[str] = []
    read: dict[Path, list[Invocation]] = {}
    for path in authored():
        for command in commands(path):
            try:
                read.setdefault(path, []).extend(checked(command))
            except CommandError as error:
                wrong.append(f"{path.relative_to(ROOT)}: {error}")
    assert wrong == []
    # An empty selection proves nothing: a reader that loses commands falls below its floor.
    counts = Counter[str]()
    for path, runs in read.items():
        counts[path.suffix] += len(runs)
    assert {suffix: counts[suffix] for suffix in FLOORS if counts[suffix] < FLOORS[suffix]} == {}
    assert set(PROFILES.glob("*.json")) <= read.keys()
    assert read[VALIDATION] == [Invocation(projector_of("pi"), "pi")]


def test_a_workflow_that_runs_the_wrong_projector_is_found(tmp_path: Path) -> None:
    owner = projector_of("pi")
    other = next(projector for projector in Projector if projector is not owner)
    copy = tmp_path / VALIDATION.name
    _ = copy.write_text(VALIDATION.read_text().replace(owner, other))
    with pytest.raises(
        CommandError, match=f"^WRONG_PROJECTOR: {owner} publishes pi; found {other}$"
    ):
        _ = [checked(command) for command in commands(copy)]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        pytest.param(
            "runs: {steps: [{run: python3 tools/project_marketplaces.py --harness codex}]}",
            "WRONG_PROJECTOR",
            id="composite-action",
        ),
        pytest.param(
            "jobs: {a: {steps: [{run: 'tools/xchg_project.py --harness ${{ matrix.h }}'}]}}",
            "NO_SINGLE_HARNESS|UNKNOWN_HARNESS",
            id="harness-in-an-expression",
        ),
        pytest.param(
            "jobs: {a: {env: {PROJECTOR: tools/xchg_project.py}}}",
            "NO_SINGLE_HARNESS",
            id="projector-in-a-variable",
        ),
        pytest.param(
            """jobs: {a: {steps: [{run: "true\\ntools/project_marketplaces.py \\\\\\n --harness amp"}]}}""",
            "WRONG_PROJECTOR",
            id="continued-line",
        ),
    ],
)
def test_a_workflow_command_without_its_projector_is_found(
    text: str, message: str, tmp_path: Path
) -> None:
    path = tmp_path / "workflow.yml"
    _ = path.write_text(text)
    with pytest.raises(CommandError, match=f"^({message}): "):
        _ = [checked(command) for command in commands(path)]


@pytest.mark.parametrize("harness", HOSTS)
def test_the_projector_command_names_the_projector_of_a_harness(
    harness: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert xchg_project.main(["--projector-of", harness]) == 0
    assert capsys.readouterr() == (f"{projector_of(harness)}\n", "")


def test_the_projector_command_refuses_a_harness_without_a_projector(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert xchg_project.main(["--projector-of", "unknown"]) == 1
    out, err = capsys.readouterr()
    failure = {"type": "XCHG_FAILED", "message": "HARNESS_WITHOUT_PROJECTOR: unknown"}
    assert (out, json.loads(err)) == ("", failure)
    assert xchg_project.main(["--projector-of"]) == 2
    assert capsys.readouterr() == ("", xchg_project.USAGE + "\n")


@pytest.mark.parametrize(
    ("command", "message"),
    [
        ("tools/project_marketplaces.py --harness github-copilot", "WRONG_PROJECTOR"),
        ("tools/xchg_project.py --harness pi", "WRONG_PROJECTOR"),
        ("true && python3 ./tools/project_marketplaces.py --harness amp; true", "WRONG_PROJECTOR"),
        ("python3 tools/xchg_project.py", "NO_SINGLE_HARNESS"),
        ("python3 tools/xchg_project.py --harness", "NO_SINGLE_HARNESS"),
        ("python3 tools/xchg_project.py; echo --harness claude", "NO_SINGLE_HARNESS"),
        ("python3 tools/xchg_project.py --harness cursor", "UNKNOWN_HARNESS"),
        ("sh -c 'python3 tools/xchg_project.py --harness codex'", "UNREADABLE_COMMAND"),
        ("python3 tools/xchg_project.py --harness 'claude", "UNREADABLE_COMMAND"),
    ],
)
def test_a_command_that_misses_its_projector_is_a_named_failure(command: str, message: str) -> None:
    with pytest.raises(CommandError, match=f"^{message}: "):
        _ = checked(command)


def test_a_command_can_run_several_projectors() -> None:
    command = (
        'python3 tools/xchg_project.py --source . --harness claude --out "$(mktemp -d)/claude"'
        " && python3 tools/project_marketplaces.py --source . --harness pi --out /tmp/pi"
    )
    assert checked(command) == [
        Invocation(Projector.XCHG, "claude"),
        Invocation(Projector.NATIVE, "pi"),
    ]
    assert checked("node tools/validate-source-graph.mjs") == []
