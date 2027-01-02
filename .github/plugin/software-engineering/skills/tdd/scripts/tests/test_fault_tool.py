"""The stand-in for a command: the real command without a rule, and the rule's failure with one."""

import json
import os
import shutil
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import fault_sweep
import pytest

SOURCE: Final = Path(fault_sweep.__file__).with_name("fault_tool.py")


@dataclass
class Git:
    root: Path

    def __post_init__(self) -> None:
        (self.root / "bin").mkdir()
        (self.root / "work").mkdir()
        tool = self.root / "bin/git"
        _ = tool.write_text(f"#!{sys.executable} -IS\n{SOURCE.read_text()}")
        tool.chmod(0o755)

    def rule(self, **fields: object) -> None:
        _ = (self.root / "rules").write_text(json.dumps([{"tool": "git", **fields}]))

    def __call__(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        environment = {
            **os.environ,
            "PATH": f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "TOOL_RULES": str(self.root / "rules"),
            "TOOL_LOG": str(self.root / "log"),
        }
        return subprocess.run(
            ["git", *arguments],
            cwd=self.root / "work",
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def calls(self) -> list[tuple[list[str], str]]:
        lines = (self.root / "log").read_text().splitlines()
        return [(json.loads(line)["arguments"], json.loads(line)["fault"]) for line in lines]


@pytest.fixture
def git(tmp_path: Path) -> Git:
    return Git(tmp_path)


def test_without_a_rule_the_real_command_runs(git: Git) -> None:
    real = shutil.which("git")
    assert real is not None
    expected = subprocess.run([real, "--version"], capture_output=True, text=True, check=True)
    assert git("--version").stdout == expected.stdout
    assert git("init", "-q").returncode == 0
    assert (git.root / "work/.git").is_dir()
    assert git.calls() == [(["--version"], "REAL"), (["init", "-q"], "REAL")]


def test_a_rule_fails_only_the_calls_that_it_names(git: Git) -> None:
    git.rule(arguments=["init", "-q"], fault="FAILED", times=1, exit=7, stderr="fatal: no")
    assert git("--version").returncode == 0
    failed = git("init", "--bare", "-q")
    assert (failed.returncode, failed.stderr) == (7, "fatal: no\n")
    assert not (git.root / "work/HEAD").exists()
    assert git("init", "-q").returncode == 0
    assert [fault for _, fault in git.calls()] == ["REAL", "FAILED", "REAL"]


def test_zero_times_is_every_call(git: Git) -> None:
    git.rule(fault="FAILED", times=0)
    assert [git("--version").returncode for _ in range(3)] == [128, 128, 128]


def test_a_command_can_die_after_its_work_with_half_of_its_output(git: Git) -> None:
    whole = git("--version").stdout
    git.rule(fault="DIED", times=1)
    died = git("--version")
    assert died.returncode == -signal.SIGKILL
    assert died.stdout == whole[: len(whole) // 2]
