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

from xchg_ir import Harness

root = Path(__file__).resolve().parents[1]


def archived_tree(harness: Harness) -> str | None:
    """The plugin directory in the tree that a release archives, or `None` when it archives none."""
    match harness:
        case Harness.CODEX:
            return ".agents/plugins"
        case Harness.GITHUB_COPILOT:
            return ".github/plugin"
        case Harness.AMP:
            return ".amp/plugins"
        case Harness.PI | Harness.CLAUDE:
            return None


def archived() -> dict[str, str]:
    """The plugin directory of each host whose tree a release archives."""
    trees = {harness.value: archived_tree(harness) for harness in Harness}
    return {harness: tree for harness, tree in trees.items() if tree is not None}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument(
        "--out", type=Path, help="Retain verified projections in a fresh external directory"
    )
    arguments = parser.parse_args()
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
        for harness in archived():
            result = subprocess.run(
                [
                    "python3",
                    "tools/xchg_project.py",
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
        for harness, plugin_tree in archived().items():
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
