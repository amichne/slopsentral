from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_forbidden_branch_is_rejected(tmp_path: Path) -> None:
    fixture = ROOT / "tools/python_checks/fixtures/non_exhaustive.py"
    config = tmp_path / "pyrightconfig.json"
    _ = config.write_text(json.dumps({"typeCheckingMode": "strict", "pythonVersion": "3.12"}))
    result = subprocess.run(
        [sys.executable, "-m", "pyright", "--project", str(config), "--outputjson", str(fixture)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert report["summary"]["filesAnalyzed"] == 1
    errors = [item for item in report["generalDiagnostics"] if item["severity"] == "error"]
    assert len(errors) == 1
    assert errors[0]["rule"] == "reportArgumentType"
    assert "Literal['invalid']" in errors[0]["message"]
    assert "Never" in errors[0]["message"]


PYTHON_TOOLING = ROOT / "source/skills/python-tooling"
SKILL_PYTHON = (
    "assets/standalone.py",
    "assets/setup.py",
    "scripts/scaffold.py",
    "scripts/lock_hosts.py",
)
PUBLIC_HOSTS = ("--allow", "pypi.org", "--allow", "files.pythonhosted.org")


def pyrefly(*arguments: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pyrefly", *arguments, "--python-interpreter-path", sys.executable],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def test_pyrefly_rejects_forbidden_branch(tmp_path: Path) -> None:
    fixture = ROOT / "tools/python_checks/fixtures/non_exhaustive.py"
    config = tmp_path / "pyrefly.toml"
    _ = config.write_text('preset = "all"\npython-version = "3.12"\n')
    result = pyrefly(
        "check", "--config", str(config), "--output-format", "json", str(fixture), cwd=tmp_path
    )
    assert result.returncode == 1, result.stderr
    errors = [item for item in json.loads(result.stdout)["errors"] if item["severity"] == "error"]
    assert [item["name"] for item in errors] == ["bad-argument-type"]
    assert "Literal['invalid']" in errors[0]["description"]
    assert "Never" in errors[0]["description"]


def test_skill_python_passes_its_own_pyrefly_contract() -> None:
    config = str(PYTHON_TOOLING / "assets/pyproject.toml")
    checked = pyrefly("check", "--config", config, *SKILL_PYTHON, cwd=PYTHON_TOOLING)
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "Extra keys found in config" not in checked.stderr
    coverage = pyrefly(
        "coverage",
        "check",
        "--strict",
        "--fail-under",
        "100",
        "--config",
        config,
        *SKILL_PYTHON,
        cwd=PYTHON_TOOLING,
    )
    assert coverage.returncode == 0, coverage.stdout + coverage.stderr


def lock_hosts(*arguments: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(PYTHON_TOOLING / "scripts/lock_hosts.py"), *arguments],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def test_every_configured_check_path_exists() -> None:
    # Ruff, Pyright, pytest, and tsc skip an include entry that matches nothing,
    # so a deleted file leaves its entry behind without failing any check.
    tool = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]
    entries: dict[str, list[str]] = {
        "pyright.include": tool["pyright"]["include"],
        "pyright.extraPaths": tool["pyright"]["extraPaths"],
        "ruff.include": tool["ruff"]["include"],
        "pytest.pythonpath": tool["pytest"]["ini_options"]["pythonpath"],
        "pytest.testpaths": tool["pytest"]["ini_options"]["testpaths"],
    }
    for config in ("tools/pi-tsconfig.json", "tools/promptfoo/tsconfig.json"):
        directory = (ROOT / config).parent.relative_to(ROOT)
        includes: list[str] = json.loads((ROOT / config).read_text())["include"]
        entries[f"{config}.include"] = [os.path.normpath(directory / item) for item in includes]

    def present(path: str) -> bool:
        # Python 3.12's Path.glob rejects ".", so test literal paths directly.
        return (ROOT / path).exists() or any(ROOT.glob(path))

    missing = {
        owner: absent
        for owner, paths in entries.items()
        if (absent := [path for path in paths if not present(path)])
    }
    assert missing == {}


def test_committed_uv_locks_name_only_public_hosts() -> None:
    tracked = subprocess.run(
        ["git", "ls-files", "-z", "*.lock"], cwd=ROOT, capture_output=True, check=True
    ).stdout.decode()
    # The root knowledge.lock is the claim ledger's JSON attestation record, not a uv lock.
    locks = [path for path in tracked.split("\0") if path and path != "knowledge.lock"]
    assert "uv.lock" in locks
    result = lock_hosts(*PUBLIC_HOSTS, *locks, cwd=ROOT)
    assert result.returncode == 0, result.stdout + result.stderr
    assert {item["type"] for item in json.loads(result.stdout)} == {"CLEAN"}


def test_lock_hosts_names_each_failure(tmp_path: Path) -> None:
    private = tmp_path / "private mirror $(touch marker).lock"
    _ = private.write_text(
        'version = 1\n[[package]]\nname = "six"\n'
        'source = { registry = "https://mirror.example.test/simple" }\n'
    )
    clean = tmp_path / "clean.lock"
    _ = clean.write_text(
        'version = 1\n[[package]]\nsource = { registry = "https://pypi.org/simple" }\n'
    )
    not_a_lock = tmp_path / "notes.lock"
    _ = not_a_lock.write_text("not = [toml\n")
    result = lock_hosts(
        *PUBLIC_HOSTS,
        str(clean),
        str(private),
        str(not_a_lock),
        str(tmp_path / "absent.lock"),
        cwd=tmp_path,
    )
    assert result.returncode == 1, result.stderr
    assert json.loads(result.stdout) == [
        {"type": "CLEAN", "lock": str(clean)},
        {"type": "FOREIGN_HOSTS", "lock": str(private), "hosts": ["mirror.example.test"]},
        {"type": "NOT_A_LOCK", "lock": str(not_a_lock)},
        {"type": "UNREADABLE", "lock": str(tmp_path / "absent.lock")},
    ]
    assert not (tmp_path / "marker").exists()
    missing_allow = lock_hosts(str(clean), cwd=tmp_path)
    assert missing_allow.returncode == 2
    assert json.loads(missing_allow.stdout)["type"] == "INVALID_ARGUMENTS"


def test_pep723_isolation(tmp_path: Path) -> None:
    script = ROOT / "source/skills/python-tooling/assets/standalone.py"
    sample = tmp_path / "sample.txt"
    _ = sample.write_text("hello\n")
    result = subprocess.run(
        ["uv", "run", "--locked", "--script", str(script), str(sample)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"type": "SUMMARY", "lines": 1, "characters": 6}
    assert list(tmp_path.glob("*.lock")) == []


def test_scaffold_exposes_locked_commands_without_a_checkout_uv_pin(tmp_path: Path) -> None:
    script = ROOT / "source/skills/python-tooling/scripts/python-scaffold"
    destination = tmp_path / "project with spaces"
    _ = subprocess.run(
        [str(script), "--out", str(destination)],
        check=True,
    )

    config = tomllib.loads((destination / "uv.toml").read_text())
    assert config["no-build"] is True
    assert "required-version" not in config
    project = tomllib.loads((destination / "pyproject.toml").read_text())
    development = project["dependency-groups"]["dev"]
    assert "pyrefly==1.5.3" in development
    assert not any(requirement.startswith("pyright") for requirement in development)
    assert project["tool"]["pyrefly"]["preset"] == "all"
    for filename in ("standalone.py.lock", "setup.py.lock"):
        assert (destination / filename).is_file()
    assert not (destination / "mise.toml").exists()
    if os.name != "posix":
        pytest.skip("Direct shebang commands on PATH need a POSIX host.")
    for command, script in (("text-summary", "standalone.py"), ("automation-setup", "setup.py")):
        assert (destination / "bin" / command).resolve() == destination / script
        assert (destination / "bin" / f"{command}.lock").resolve() == destination / f"{script}.lock"
    ignored = (destination / ".gitignore").read_text().splitlines()
    assert "uv.lock" not in ignored
    assert "*.py.lock" not in ignored
    sample = tmp_path / "sample with spaces.txt"
    _ = sample.write_text("hello\n")
    result = subprocess.run(
        [str(destination / "bin/text-summary"), str(sample)],
        cwd=destination,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"type": "SUMMARY", "lines": 1, "characters": 6}
    rejected = subprocess.run(
        ["text-summary", str(tmp_path / "absent")],
        cwd=tmp_path,
        env={**os.environ, "PATH": os.pathsep.join([str(destination / "bin"), os.environ["PATH"]])},
        text=True,
        capture_output=True,
        check=False,
    )
    assert rejected.returncode == 1, rejected.stderr
    assert json.loads(rejected.stdout) == {"type": "UNREADABLE"}
