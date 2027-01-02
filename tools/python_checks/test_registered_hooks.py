"""Each host gets exactly the hook files that this file names, from the real source graph.

Codex reads one file for each hook. `test_claude_projection.py` and `test_copilot_projection.py`
state the one document of their host, and `xchg_check.py` states each hook that a host loses.
"""

from __future__ import annotations

import json
import os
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
HOOKS = ("agent-conduct-context", "generated-edit-guard", "skill-route")
# Every file of hooks below the directory of the one plugin that has them.
HOOK_FILES: dict[Harness, list[str]] = {
    Harness.CODEX: [f"hooks/{name}.hooks.json" for name in HOOKS],
    Harness.GITHUB_COPILOT: ["hooks.json"],
    # Amp runs no hook. It loads the instructions in process, and it has nothing in place of the
    # guard and of the skill route.
    Harness.AMP: [],
    # The extension of xchg runs the hooks that `xchg/plugin.json` states. See the test below.
    Harness.PI: [],
    Harness.CLAUDE: ["hooks/hooks.json"],
}


@pytest.fixture(scope="module")
def frozen(tmp_path_factory: pytest.TempPathFactory) -> Frozen:
    return xchg_project.admit(ROOT, tmp_path_factory.mktemp("source").resolve())


def test_every_host_has_expected_hook_files() -> None:
    assert HOOK_FILES.keys() == set(Harness)


@pytest.mark.parametrize("harness", HOOK_FILES)
def test_a_host_gets_only_the_hook_files_that_it_reads(
    harness: Harness, frozen: Frozen, tmp_path: Path
) -> None:
    """A file that no host reads could still be named later, and its hooks would run twice."""
    document = xchg_project.render(frozen)
    stated = [
        (plugin["name"], component["name"])
        for plugin in tables(document["plugins"])
        for component in tables(plugin["components"])
        if component["kind"] == "HOOK_BINDINGS"
    ]
    assert stated == [("software-engineering", name) for name in HOOKS]
    out = tmp_path / "out"
    _project(harness, out)
    found = sorted(path.relative_to(out).as_posix() for path in out.rglob("*hooks.json"))
    (bundle,) = (path.parent for path in out.rglob("software-engineering/hooks"))
    plugin = bundle.relative_to(out).as_posix()
    assert found == [f"{plugin}/{path}" for path in HOOK_FILES[harness]]


def _project(harness: Harness, out: Path) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "tools/xchg_project.py",
            *("--source", ".", "--harness", harness, "--out", str(out)),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_pi_runs_every_hook_and_gets_the_instructions_once(tmp_path: Path) -> None:
    """The context hook delivers the instructions, so the extension must add none of them."""
    out = tmp_path / "out"
    _project(Harness.PI, out)
    package = out / ".pi/slopsentral"
    (stated,) = package.glob("*/xchg/plugin.json")
    plugin = stated.parents[1]
    data = table(json.loads(stated.read_bytes()))
    assert (data["plugin"], data["instructions"], data["mcp"]) == ("software-engineering", [], [])
    hooks = {
        str(hook["name"]): tables(table(hook["bindings"])["bindings"])
        for hook in tables(data["hooks"])
    }
    authored = {
        name: tables(
            table(
                table(json.loads((ROOT / f"source/hooks/{name}.hook.json").read_bytes()))[
                    "bindings"
                ]
            )["bindings"]
        )
        for name in HOOKS
    }
    assert hooks == authored
    instructions = sorted(path.name for path in (plugin / "instructions").iterdir())
    assert instructions == ["agent-conduct.md", "type-driven-design.md"]
    manifests = [table(json.loads((at / "package.json").read_bytes())) for at in (package, plugin)]
    assert [table(manifest["pi"])["extensions"] for manifest in manifests] == [
        ["./software-engineering/xchg/extension.mjs"],
        ["./xchg/extension.mjs"],
    ]
    assert [manifest["engines"] for manifest in manifests] == [{"node": ">=22.19.0"}] * 2


def test_codex_registers_the_context_the_guard_and_the_skill_route(tmp_path: Path) -> None:
    out = tmp_path / "marketplace"
    _project(Harness.CODEX, out)
    bundles = out / ".agents/plugins"
    manifests = {
        path.parents[1].name: table(json.loads(path.read_bytes()))
        for path in bundles.glob("*/.codex-plugin/plugin.json")
    }
    # The manifest is the only registration: no plugin has a `hooks/hooks.json` for discovery.
    assert list(bundles.glob("*/hooks/hooks.json")) == []
    assert {name: fields["hooks"] for name, fields in manifests.items() if "hooks" in fields} == {
        "software-engineering": [
            "./hooks/agent-conduct-context.hooks.json",
            "./hooks/generated-edit-guard.hooks.json",
            "./hooks/skill-route.hooks.json",
        ]
    }
    hooks = bundles / "software-engineering/hooks"
    context = {
        "type": "command",
        "command": 'uv run --no-config --frozen --script "$PLUGIN_ROOT/hooks/inject-instruction-context.py" '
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
    guard = {
        "type": "command",
        "command": 'uv run --no-config --frozen --script "$PLUGIN_ROOT/hooks/generated-edit-guard.py"',
        "timeout": 10,
        "statusMessage": "Checking for edits to generated files",
    }
    assert json.loads((hooks / "generated-edit-guard.hooks.json").read_bytes()) == {
        "hooks": {
            "PreToolUse": [
                {"matcher": "Edit|Write|MultiEdit|NotebookEdit|apply_patch", "hooks": [guard]},
            ]
        }
    }

    def route(status: str) -> dict[str, object]:
        return {
            "type": "command",
            "command": 'uv run --no-config --frozen --script "$PLUGIN_ROOT/hooks/skill-route.py"',
            "timeout": 10,
            "statusMessage": status,
        }

    assert json.loads((hooks / "skill-route.hooks.json").read_bytes()) == {
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": "Edit|Write|MultiEdit|NotebookEdit|apply_patch",
                    "hooks": [route("Checking which skill governs the edit")],
                },
                {"matcher": "Bash", "hooks": [route("Checking which skill governs the command")]},
            ]
        }
    }
    for name in ("skill-route.py.lock", "tool_call.py", "xchg_governs.py", "xchg_jsonvalue.py"):
        assert (hooks / name).read_bytes() == (ROOT / "source/hooks" / name).read_bytes(), name
    # The event of a Codex edit, and the name that Codex has for a plugin skill.
    patch = "*** Begin Patch\n*** Update File: tools/report.py\n@@\n-a\n+b\n*** End Patch\n"
    event = {
        "session_id": "s",
        "transcript_path": None,
        "cwd": str(tmp_path),
        "hook_event_name": "PreToolUse",
        "turn_id": "t",
        "tool_name": "apply_patch",
        "tool_input": {"command": patch},
    }
    (temporary := tmp_path / "temporary").mkdir()
    _ = subprocess.run(("git", "init", "-q", str(tmp_path)), check=True)
    answers = [
        subprocess.run(
            [sys.executable, str(hooks / "skill-route.py")],
            input=json.dumps(event),
            env={**os.environ, "TMPDIR": str(temporary), "XDG_RUNTIME_DIR": ""},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for _ in range(2)
    ]
    denial = table(table(json.loads(answers[0]))["hookSpecificOutput"])
    assert denial["permissionDecision"] == "deny"
    assert (
        "$software-engineering:portable-scripts, $software-engineering:type-driven-design."
        in str(denial["permissionDecisionReason"])
    )
    assert answers[1] == ""
