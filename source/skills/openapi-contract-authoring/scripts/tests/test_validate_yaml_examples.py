#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["pyyaml==6.0.3", "pytest==8.4.2"]
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
from __future__ import annotations

import importlib.util
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

if TYPE_CHECKING:
    from importlib.machinery import ModuleSpec
    from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[1] / "validate-yaml-examples.py"
SPEC: ModuleSpec | None = importlib.util.spec_from_file_location("validate_yaml_examples", SCRIPT)
assert SPEC
assert SPEC.loader
VALIDATOR: ModuleType = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VALIDATOR)


class ValidateYamlExamplesTest(unittest.TestCase):
    def run_validator(self, document: str) -> tuple[int, str, str]:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory).resolve()
            references = root / "references"
            references.mkdir()
            _ = (references / "case.openapi.yaml").write_text(document, encoding="utf-8")
            stdout = io.StringIO()
            stderr = io.StringIO()
            previous_directory = Path.cwd()
            try:
                os.chdir(root)
                with (
                    patch.object(VALIDATOR, "REFERENCE_DIR", references),
                    redirect_stdout(stdout),
                    redirect_stderr(stderr),
                ):
                    return_code = VALIDATOR.main()
            finally:
                os.chdir(previous_directory)
        return return_code, stdout.getvalue(), stderr.getvalue()

    def test_accepts_non_nullable_contract(self) -> None:
        return_code, stdout, stderr = self.run_validator(
            "type: object\nproperties:\n  name:\n    type: string\n"
        )

        assert return_code == 0
        assert "OK references/case.openapi.yaml" in stdout
        assert stderr == ""

    def test_rejects_nullable_contract(self) -> None:
        return_code, stdout, stderr = self.run_validator(
            'type: object\nproperties:\n  name:\n    type: [string, "null"]\n'
        )

        assert return_code == 1
        assert stdout == ""
        assert "type unions cannot include null" in stderr


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([str(Path(__file__).resolve()), *sys.argv[1:]]))
