"""Each host registers exactly the hooks that this file names, from the real source graph.

xchg reports no finding for a hook that the emitter ships as a plain file. For Codex the xchg
check expects no hook finding, so it cannot see that loss there.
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
ROUTE = ("software-engineering", "skill-route", "hooks/skill-route.hooks.json")
# The plugin, the name, and the path of every `HOOKS` component in the IR of each host.
REGISTERED: dict[Harness, list[tuple[str, str, str]]] = {
    # No hook declares `codexActivation`, so Codex registers every hook that a plugin selects.
    Harness.CODEX: [CONTEXT, GUARD, ROUTE],
    # Copilot has no activation field, so it registers every hook that a plugin selects.
    Harness.GITHUB_COPILOT: [CONTEXT, GUARD, ROUTE],
    # An Amp bundle cannot register a hook; its entrypoint loads the instructions in process.
    Harness.AMP: [],
    # Pi loads the instructions in process, and the Pi adapter runs no hook on tool calls.
    Harness.PI: [],
    # Each hook declares `claudeActivation: automatic`.
    Harness.CLAUDE: [CONTEXT, GUARD, ROUTE],
}
# The hooks that a host gets as a reference file only. Nothing on that host starts one of them.
NOT_RUN: dict[Harness, list[tuple[str, str, str]]] = {
    Harness.CODEX: [],
    Harness.GITHUB_COPILOT: [],
    # Amp and Pi deliver the context without its hook. They have nothing in place of the guard and
    # of the skill route.
    Harness.AMP: [CONTEXT, GUARD, ROUTE],
    Harness.PI: [CONTEXT, GUARD, ROUTE],
    Harness.CLAUDE: [],
}


@pytest.fixture(scope="module")
def frozen(tmp_path_factory: pytest.TempPathFactory) -> Frozen:
    return xchg_project.admit(ROOT, tmp_path_factory.mktemp("source").resolve())


def test_every_host_has_expected_registered_hooks() -> None:
    assert REGISTERED.keys() == set(Harness)
    assert NOT_RUN.keys() == set(Harness)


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


@pytest.mark.parametrize("harness", NOT_RUN)
def test_a_host_gets_exactly_these_hooks_as_reference_files(
    harness: Harness, frozen: Frozen
) -> None:
    document, _ = xchg_project.render(harness, frozen)
    references = [
        (plugin["name"], Path(str(file["path"])).name.removesuffix(".hooks.json"), file["path"])
        for plugin in tables(document["plugins"])
        for file in tables(plugin["files"])
        if str(file["path"]).endswith(".hooks.json")
    ]
    assert sorted(references) == sorted(NOT_RUN[harness])


def test_codex_registers_the_context_the_guard_and_the_skill_route(tmp_path: Path) -> None:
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
        "software-engineering": [
            "./hooks/agent-conduct-context.hooks.json",
            "./hooks/generated-edit-guard.hooks.json",
            "./hooks/skill-route.hooks.json",
        ]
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
    guard = {
        "type": "command",
        "command": 'uv run --locked --script "$PLUGIN_ROOT/hooks/generated-edit-guard.py"',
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
            "command": 'uv run --locked --script "$PLUGIN_ROOT/hooks/skill-route.py"',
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
