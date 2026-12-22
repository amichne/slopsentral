"""Run each report reader in process, and once through its published `uv` command."""

import json
import runpy
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

PARSERS = Path(__file__).resolve().parents[1] / "parse"

type Run = Callable[..., tuple[int | str | None, dict[str, object]]]


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Run:
    def invoke(script: str, *args: str | Path) -> tuple[int | str | None, dict[str, object]]:
        path = str(PARSERS / script)
        monkeypatch.setattr(sys, "argv", [path, *map(str, args)])
        with pytest.raises(SystemExit) as stopped:
            _ = runpy.run_path(path, run_name="__main__")
        output: dict[str, object] = json.loads(capsys.readouterr().out)
        return stopped.value.code, output

    return invoke


@pytest.fixture
def run_published(tmp_path: Path) -> Run:
    def invoke(script: str, *args: str | Path) -> tuple[int | str | None, dict[str, object]]:
        result = subprocess.run(
            ["uv", "run", "--locked", "--script", PARSERS / script, *args],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        output: dict[str, object] = json.loads(result.stdout)
        return result.returncode, output

    return invoke
