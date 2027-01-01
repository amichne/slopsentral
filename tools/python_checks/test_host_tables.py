"""A table of hosts outside `xchg_ir.py` names exactly the hosts that it has to name."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from verify_marketplaces import archived
from xchg_ir import Harness

from tools.release_assets import PROVIDERS, ArchiveLayout

ROOT = Path(__file__).resolve().parents[2]
CATALOGS = """
import { catalogs } from './tools/tests/fixtures/projection-source.mjs';
console.log(JSON.stringify(Object.keys(catalogs)));
"""


def test_the_projection_tests_read_the_tree_of_every_host() -> None:
    """The Node tests project each key of this table, so a host without one has no tree test."""
    result = subprocess.run(
        ("node", "--input-type=module", "--eval", CATALOGS),
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert sorted(json.loads(result.stdout)) == sorted(Harness)


def test_the_marketplace_check_projects_every_tree_that_a_release_archives() -> None:
    assert archived() == {harness: layout.root for harness, layout in PROVIDERS.items()}


def test_a_release_archives_exactly_these_trees_in_this_order() -> None:
    assert list(PROVIDERS.items()) == [
        ("codex", ArchiveLayout(".agents/plugins", ".codex-plugin/plugin.json")),
        ("github-copilot", ArchiveLayout(".github/plugin", "plugin.json")),
        ("amp", ArchiveLayout(".amp/plugins", "package.json")),
    ]
