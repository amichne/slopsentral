"""Each host registers exactly the hooks that this file names, from the real source graph.

xchg reports no finding for a hook that the emitter ships as a plain file. For Codex the xchg
check expects no hook finding, so it cannot see that loss there.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import xchg_project
from xchg_ir import Harness

from .decoded import table, tables

if TYPE_CHECKING:
    from source_admission import Frozen

ROOT = Path(__file__).resolve().parents[2]
CONTEXT = (
    "software-engineering",
    "agent-conduct-context",
    "hooks/agent-conduct-context.hooks.json",
)
GUARD = (
    "software-engineering",
    "generated-edit-guard",
    "hooks/generated-edit-guard.hooks.json",
)
# The plugin, the name, and the path of every `HOOKS` component in the IR of each host.
REGISTERED: dict[Harness, list[tuple[str, str, str]]] = {
    # The guard declares `codexActivation: opt-in`, so Codex gets it as a reference file.
    Harness.CODEX: [CONTEXT],
    # Copilot has no activation field, so it registers every hook that a plugin selects.
    Harness.GITHUB_COPILOT: [CONTEXT, GUARD],
    # An Amp bundle cannot register a hook; its entrypoint loads the instructions in process.
    Harness.AMP: [],
    # Pi loads the instructions in process, and the Pi adapter runs no hook on tool calls.
    Harness.PI: [],
    # Both hooks declare `claudeActivation: automatic`.
    Harness.CLAUDE: [CONTEXT, GUARD],
}


@pytest.fixture(scope="module")
def frozen(tmp_path_factory: pytest.TempPathFactory) -> Frozen:
    return xchg_project.admit(ROOT, tmp_path_factory.mktemp("source").resolve())


def test_every_host_has_expected_registered_hooks() -> None:
    assert REGISTERED.keys() == set(Harness)


@pytest.mark.parametrize("harness", REGISTERED)
def test_a_host_registers_exactly_its_hooks(harness: Harness, frozen: Frozen) -> None:
    document, _ = xchg_project.render(harness, frozen)
    registered = [
        (plugin["name"], component["name"], component["path"])
        for plugin in tables(document["plugins"])
        for component in tables(plugin["components"])
        if component["kind"] == "HOOKS"
    ]
    assert sorted(registered) == sorted(REGISTERED[harness])


def test_codex_runs_the_context_hook_and_ships_the_guard_as_a_reference(tmp_path: Path) -> None:
    out = tmp_path / "marketplace"
    result = subprocess.run(
        [
            sys.executable,
            "tools/xchg_project.py",
            "--source",
            ".",
            "--harness",
            "codex",
            "--out",
            str(out),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    bundles = out / ".agents/plugins"
    manifests = {
        path.parents[1].name: table(json.loads(path.read_bytes()))
        for path in bundles.glob("*/.codex-plugin/plugin.json")
    }
    # The manifest is the only registration: no plugin has a `hooks/hooks.json` for discovery.
    assert list(bundles.glob("*/hooks/hooks.json")) == []
    assert {name: fields["hooks"] for name, fields in manifests.items() if "hooks" in fields} == {
        "software-engineering": ["./hooks/agent-conduct-context.hooks.json"]
    }
    hooks = bundles / "software-engineering/hooks"
    context = {
        "type": "command",
        "command": 'uv run --locked --script "$PLUGIN_ROOT/hooks/inject-instruction-context.py" '
        "--instruction agent-conduct --instruction type-driven-design --user-instructions",
        "timeout": 10,
        "statusMessage": "Loading agent-conduct policy",
    }
    assert json.loads((hooks / "agent-conduct-context.hooks.json").read_bytes()) == {
        "hooks": {
            "SessionStart": [
                {"matcher": "startup|resume|clear|compact|fork", "hooks": [context]},
            ]
        }
    }
    assert (hooks / "generated-edit-guard.hooks.json").is_file()
