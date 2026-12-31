#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = []
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Project and check all three providers in a managed temporary directory."""

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

from xchg_project import HarnessOwnerError, Projector, projector_of

root = Path(__file__).resolve().parents[1]


def owners(parser: argparse.ArgumentParser) -> dict[str, Projector]:
    """The projector of each verified harness; a harness without exactly one ends the run."""
    try:
        return {name: projector_of(name) for name in ("codex", "github-copilot", "amp")}
    except HarnessOwnerError as error:
        parser.exit(1, f"{error}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument(
        "--out", type=Path, help="Retain verified projections in a fresh external directory"
    )
    arguments = parser.parse_args()
    projectors = owners(parser)
    with tempfile.TemporaryDirectory(prefix="slopsentral-projections-") as temporary:
        base = Path(temporary)
        if arguments.out is not None:
            base = Path(arguments.out).resolve()
            if base.is_relative_to(root) or root.is_relative_to(base):
                parser.error("Retained output must be outside the source checkout")
            try:
                base.mkdir(parents=True, exist_ok=False)
            except OSError:
                parser.exit(2, "Retained output must be a fresh writable directory\n")
        for harness, projector in projectors.items():
            result = subprocess.run(
                [
                    "python3",
                    projector,
                    "--source",
                    ".",
                    "--harness",
                    harness,
                    "--out",
                    str(base / harness),
                ],
                cwd=root,
                check=False,
            )
            if result.returncode:
                raise SystemExit(result.returncode)
        environment = dict(
            os.environ,
            REUSE_CODEX_PROJECTION=str(base / "codex"),
            REUSE_COPILOT_PROJECTION=str(base / "github-copilot"),
            INSTRUCTION_MARKETPLACE_ROOT=str(base / "codex"),
            STOP_MARKETPLACE_ROOT=str(base / "codex"),
            SLOPSENTRAL_AMP_ROOT=str(base / "amp/.amp/plugins"),
        )
        for name in (
            "amp-projection",
            "full-plugin-delivery",
            "asset-reuse-projection",
            "instruction-delivery",
            "stop-output-contract",
        ):
            result = subprocess.run(
                ["node", "--test", f"tools/tests/{name}.test.mjs"],
                cwd=root,
                env=environment,
                check=False,
            )

            if result.returncode:
                raise SystemExit(result.returncode)
        for harness, plugin_tree in (
            ("codex", ".agents/plugins"),
            ("github-copilot", ".github/plugin"),
            ("amp", ".amp/plugins"),
        ):
            result = subprocess.run(
                [
                    "node",
                    "--test",
                    "tools/tests/openapi-installed-commands.test.mjs",
                    "tools/tests/pkl-installed-entrypoints.test.mjs",
                    "tools/tests/schema-contracts-runtime.test.mjs",
                ],
                cwd=root,
                env=dict(
                    os.environ,
                    SLOPSENTRAL_OPENAPI_SKILL_ROOT=str(
                        base
                        / harness
                        / plugin_tree
                        / "developer-tooling/skills/openapi-contract-authoring"
                    ),
                    SLOPSENTRAL_PKL_SKILL_ROOT=str(
                        base / harness / plugin_tree / "developer-tooling/skills/pkl-engineering"
                    ),
                    SLOPSENTRAL_SCHEMA_SKILL_ROOT=str(
                        base
                        / harness
                        / plugin_tree
                        / "developer-tooling/skills/manage-json-schemas"
                    ),
                ),
                check=False,
            )
            if result.returncode:
                raise SystemExit(result.returncode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
