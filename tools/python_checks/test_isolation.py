"""The environment of the person who starts the tests does not reach them."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHOW = "import json, os, conftest; print(json.dumps(dict(os.environ)))"


def test_settings_of_a_person_do_not_pass(tmp_path: Path) -> None:
    person = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "GIT_DIR": str(tmp_path / "other.git"),
        "UV_NATIVE_TLS": "true",
        "AWS_SECRET_ACCESS_KEY": "value",
        "LC_ALL": "tr_TR.UTF-8",
        "VALE_BIN": "vale",
    }
    result = subprocess.run(
        [sys.executable, "-c", SHOW],
        cwd=ROOT,
        env=person,
        capture_output=True,
        text=True,
        check=True,
    )
    for name in ("GIT_DIR", "UV_NATIVE_TLS", "AWS_SECRET_ACCESS_KEY", "tr_TR"):
        assert name not in result.stdout
    assert '"VALE_BIN": "vale"' in result.stdout
    assert f'"XDG_CACHE_HOME": "{tmp_path / ".cache"}"' in result.stdout


def test_this_run_has_an_empty_home() -> None:
    assert list(Path.home().glob(".git*")) == []
    assert "GIT_DIR" not in os.environ
