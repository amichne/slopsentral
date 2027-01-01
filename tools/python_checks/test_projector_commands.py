"""Each authored command that runs the projector names one known harness."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from collections import Counter
from itertools import pairwise
from pathlib import Path

import pytest
import xchg_project
import yaml
from xchg_ir import Harness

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
PROJECTOR = "tools/xchg_project.py"
SCRIPT = re.compile(re.escape(Path(PROJECTOR).name))
FENCED = re.compile(r"^[ \t]*(`{3,}|~{3,})[^\n]*\n(.*?)^[ \t]*\1", re.MULTILINE | re.DOTALL)
# An instruction can name every harness with this placeholder.
PLACEHOLDER = "<harness>"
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


@pytest.mark.parametrize("harness", published())
def test_the_workflow_projects_each_harness(harness: str, tmp_path: Path) -> None:
    out = str(tmp_path / f"projected-{harness}")
    assert project(harness, tmp_path) == (
        0,
        [PROJECTOR, "--source", ".", "--harness", harness, "--out", out],
    )


def test_the_workflow_rejects_an_unknown_harness(tmp_path: Path) -> None:
    status, called = project("unknown", tmp_path)
    assert (status != 0, called) == (True, [])


def test_the_workflow_publishes_only_known_harnesses() -> None:
    assert published()
    assert set(published()) <= set(Harness)


class CommandError(Exception):
    """A command names the projector but does not run it for one known harness."""


def projected(command: str) -> list[str]:
    """The harness of each projector run in a command; a script name that is no run is an error."""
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
        harness_in(segment)
        for segment in segments
        for word in segment
        if Path(word).name == Path(PROJECTOR).name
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
    if named[0] not in set(Harness):
        message = f"UNKNOWN_HARNESS: {named[0]}"
        raise CommandError(message)
    return named[0]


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
    return (
        [line.replace(PLACEHOLDER, harness) for harness in Harness]
        if PLACEHOLDER in line
        else [line]
    )


def script_lines(script: str) -> list[str]:
    """The lines of a shell script, with each continued line joined to the next one."""
    return script.replace("\\\n", " ").splitlines()


def workflow_lines(text: str) -> list[str]:
    """Every line of the values that a workflow or a composite action runs with.

    A value outside a `run` script is read too, so the projector in a variable is an error.
    `test_the_workflow_projects_each_harness` runs the matrix script
    for each harness, so that one script is left to it.
    """
    document = table(yaml.safe_load(text))
    values = strings([document.get(section) for section in ("env", "jobs", "runs")])
    executed = matrix_script()
    return [line for value in values if value != executed for line in script_lines(value)]


def commands(path: Path) -> list[str]:
    """The machine-readable commands of an authored file that name the projector."""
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


def test_every_authored_command_projects_one_known_harness() -> None:
    wrong: list[str] = []
    read: dict[Path, list[str]] = {}
    for path in authored():
        for command in commands(path):
            try:
                read.setdefault(path, []).extend(projected(command))
            except CommandError as error:
                wrong.append(f"{path.relative_to(ROOT)}: {error}")
    assert wrong == []
    # An empty selection proves nothing: a reader that loses commands falls below its floor.
    counts = Counter[str]()
    for path, runs in read.items():
        counts[path.suffix] += len(runs)
    assert {suffix: counts[suffix] for suffix in FLOORS if counts[suffix] < FLOORS[suffix]} == {}
    assert set(PROFILES.glob("*.json")) <= read.keys()
    assert read[VALIDATION] == ["pi"]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        pytest.param(
            "runs: {steps: [{run: python3 tools/xchg_project.py --harness cursor}]}",
            "UNKNOWN_HARNESS",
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
            """jobs: {a: {steps: [{run: "true\\ntools/xchg_project.py \\\\\\n --harness cursor"}]}}""",
            "UNKNOWN_HARNESS",
            id="continued-line",
        ),
    ],
)
def test_a_workflow_command_without_a_known_harness_is_found(
    text: str, message: str, tmp_path: Path
) -> None:
    path = tmp_path / "workflow.yml"
    _ = path.write_text(text)
    with pytest.raises(CommandError, match=f"^({message}): "):
        _ = [projected(command) for command in commands(path)]


@pytest.mark.parametrize(
    "options",
    [
        [],
        ["--source", ".", "--harness", "cursor", "--out", "out"],
        ["--source", ".", "--harness", "pi"],
        ["--source", ".", "--harness", "pi", "--out", "out", "--profile", "p"],
    ],
)
def test_the_projector_refuses_an_invalid_command(
    options: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert xchg_project.main(options) == 2
    assert capsys.readouterr() == ("", xchg_project.USAGE + "\n")
    assert xchg_project.USAGE == (
        "Use --source <repo> --harness codex|github-copilot|amp|pi|claude --out <new-directory>"
    )


@pytest.mark.parametrize(
    ("command", "message"),
    [
        ("true && python3 ./tools/xchg_project.py --harness cursor; true", "UNKNOWN_HARNESS"),
        ("python3 tools/xchg_project.py", "NO_SINGLE_HARNESS"),
        ("python3 tools/xchg_project.py --harness", "NO_SINGLE_HARNESS"),
        ("python3 tools/xchg_project.py; echo --harness claude", "NO_SINGLE_HARNESS"),
        ("python3 tools/xchg_project.py --harness cursor", "UNKNOWN_HARNESS"),
        ("sh -c 'python3 tools/xchg_project.py --harness codex'", "UNREADABLE_COMMAND"),
        ("python3 tools/xchg_project.py --harness 'claude", "UNREADABLE_COMMAND"),
    ],
)
def test_a_command_without_one_known_harness_is_a_named_failure(command: str, message: str) -> None:
    with pytest.raises(CommandError, match=f"^{message}: "):
        _ = projected(command)


def test_a_command_can_project_several_harnesses() -> None:
    command = (
        'python3 tools/xchg_project.py --source . --harness claude --out "$(mktemp -d)/claude"'
        " && python3 ./tools/xchg_project.py --source . --harness pi --out /tmp/pi"
    )
    assert projected(command) == ["claude", "pi"]
    assert projected("node tools/validate-source-graph.mjs") == []
