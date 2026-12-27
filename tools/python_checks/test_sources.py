from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from .gates import Stage, plan
from .sources import Sources, Undiscovered, discover

ROOT = Path(__file__).resolve().parents[2]
CONFIG = """[tool.pyrefly]
project-excludes = ["wrong/on_purpose.py"]
preset = "strict"
enabled-ignores = []

[tool.ruff]
include = ["app/main.py"]
force-exclude = true
extend-exclude = ["bin", "**/fixtures"]

[tool.ruff.lint]
select = ["F", "PGH"]
"""
WEAKER = """[tool.pyrefly]
preset = "off"

[tool.ruff.lint]
select = ["E9"]

[tool.ruff.format]
exclude = ["*"]
"""
WRONG = "count: int = 'text'\n"


def write(root: Path, name: str, text: str = "") -> None:
    file = root / name
    file.parent.mkdir(parents=True, exist_ok=True)
    _ = file.write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _ = subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    write(tmp_path, "pyproject.toml", CONFIG)
    write(tmp_path, "wrong/on_purpose.py", WRONG)
    write(tmp_path, "app/main.py", "count: int = 1\n")
    _ = subprocess.run(["git", "add", "--all"], cwd=tmp_path, check=True)
    return tmp_path


def test_a_file_is_found_wherever_it_is_and_before_it_is_staged(repo: Path) -> None:
    write(repo, "new/place/module.py")
    write(repo, "bin/command", "#!/usr/bin/env -S uv run --locked --script\n")
    write(repo, "template.py.tmpl", "#!/usr/bin/env python3\n")
    write(repo, ".hidden/hook.py")
    write(repo, "app/fixtures/data.py")
    write(repo, "bin/shell", "#!/bin/sh\n# python\n")
    write(repo, "notes.md", "python\n")
    assert discover(repo) == Sources(
        (
            ".hidden/hook.py",
            "app/fixtures/data.py",
            "app/main.py",
            "bin/command",
            "new/place/module.py",
            "template.py.tmpl",
        )
    )


def test_only_generated_ignored_and_linked_files_are_left_out(repo: Path) -> None:
    write(repo, ".gitattributes", "/out/** linguist-generated generator=copy\n")
    write(repo, ".gitignore", "/cache/\n")
    write(repo, "out/copy.py")
    write(repo, "cache/tool.py")
    (repo / "link.py").symlink_to("app/main.py")
    assert discover(repo) == Sources(("app/main.py",))


@pytest.mark.parametrize(
    ("excludes", "reason"),
    [
        ('["app/*.py"]', "exact paths, not globs"),
        ('["**/fixtures"]', "exact paths, not globs"),
        ('["."]', "exact paths, not globs"),
        ("[1]", "exact paths, not globs"),
        ('"app"', "must be an array"),
        ('["app/deleted.py"]', "names no Python file: app/deleted.py"),
        ('["app", "wrong"]', "found no Python file"),
    ],
)
def test_an_exclusion_that_could_hide_a_file_stops_the_check(
    repo: Path, excludes: str, reason: str
) -> None:
    write(repo, "pyproject.toml", f"[tool.pyrefly]\nproject-excludes = {excludes}\n")
    found = discover(repo)
    assert isinstance(found, Undiscovered)
    assert reason in found.reason


def test_a_directory_without_git_stops_the_check(tmp_path: Path) -> None:
    write(tmp_path, "pyproject.toml", CONFIG)
    write(tmp_path, "wrong/on_purpose.py", WRONG)
    assert isinstance(discover(tmp_path), Undiscovered)


def check(root: Path, stage: Stage) -> subprocess.CompletedProcess[str]:
    sources = discover(root)
    assert isinstance(sources, Sources)
    command = next(item for item in plan(sources) if item.stage is stage)
    # The gate starts each tool with `uv run --locked`; this repository has no uv project.
    assert command.arguments[:2] == ("run", "--locked")
    return subprocess.run(
        [sys.executable, "-m", *command.arguments[2:]],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("new/place/module.py", WRONG),
        ("bin/command", f"#!/usr/bin/env python3\n{WRONG}"),
        ("app/fixtures/data.py", WRONG),
        (".hidden/hook.py", WRONG),
        ("nested/module.py", WRONG),
        ("app/quiet.py", WRONG.replace("\n", "  # pyrefly: ignore\n")),
    ],
)
def test_a_wrong_program_cannot_escape_the_type_check(repo: Path, name: str, text: str) -> None:
    write(repo, "nested/pyproject.toml", WEAKER)
    control = check(repo, Stage.TYPES)
    assert control.returncode == 0, control.stdout + control.stderr
    write(repo, name, text)
    checked = check(repo, Stage.TYPES)
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert f"{name}:" in checked.stdout
    assert "[bad-assignment]" in checked.stdout


@pytest.mark.parametrize(
    ("stage", "text", "message"),
    [
        (Stage.LINT, "import os\n", "F401"),
        (Stage.LINT, "# ruff: noqa\nimport os\n", "PGH004"),
        (Stage.FORMAT, "count: int=1\n", "Would reformat"),
    ],
)
@pytest.mark.parametrize(
    "name",
    [
        "new/place/module.py",
        "bin/command",
        "template.py.tmpl",
        "app/fixtures/data.py",
        ".hidden/hook.py",
        "nested/module.py",
    ],
)
def test_a_wrong_program_cannot_escape_ruff(
    repo: Path, name: str, stage: Stage, text: str, message: str
) -> None:
    write(repo, "nested/pyproject.toml", WEAKER)
    control = check(repo, stage)
    assert control.returncode == 0, control.stdout + control.stderr
    write(repo, name, f"#!/usr/bin/env python3\n{text}")
    checked = check(repo, stage)
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert message in checked.stdout
    assert name in checked.stdout


def test_this_repository_leaves_out_only_programs_that_are_wrong_on_purpose() -> None:
    found = discover(ROOT)
    assert isinstance(found, Sources)
    assert "tools/python_checks/test_sources.py" in found.paths
    assert "source/skills/pkl-engineering/scripts/pkl_agent" in found.paths
    assert not any(path.startswith((".agents/", ".github/plugin/")) for path in found.paths)
