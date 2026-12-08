"""Work loop: phase inference, once-per-session skill gates, host protocol, and policy agreement."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path, PurePosixPath
from typing import cast

import pytest

HOOKS = Path(__file__).resolve().parents[1]
SCRIPT = HOOKS / "work-loop.py"
POLICY = HOOKS.parent / "instructions/agent-conduct.md"
DISCOVERY = HOOKS.parent / "evals/promptfoo/discovery.mts"
SKILLS = HOOKS.parent / "skills"
_loader = SourceFileLoader("work_loop", str(SCRIPT))
_spec = importlib.util.spec_from_loader(_loader.name, _loader)
assert _spec is not None
loop = importlib.util.module_from_spec(_spec)
sys.modules[_loader.name] = loop
_loader.exec_module(loop)

ROOT = Path("/work/repo")


def act(tool: str, **arguments: object) -> object:
    return loop.classify(tool, dict(arguments), ROOT)


def edited(*paths: str) -> object:
    return loop.Edit(tuple(PurePosixPath(path) for path in paths))


def run(state: object, *actions: object) -> tuple[list[object], object]:
    decisions: list[object] = []
    for action in actions:
        decision, state = loop.decide(state, action)
        decisions.append(decision)
    return decisions, state


def test_classification_follows_the_governed_actions() -> None:
    assert act("Skill", skill="software-engineering:tdd") == loop.SkillLoad(loop.Skill("tdd"))
    assert act("Read", file_path="/x/skills/python-tooling/SKILL.md") == loop.SkillLoad(
        loop.Skill("python-tooling")
    )
    assert act("Edit", file_path="/work/repo/src/Order.kt") == edited("src/Order.kt")
    assert act("Write", file_path="tools/report.py") == edited("tools/report.py")
    assert act("Bash", command="git push -u origin task") == loop.Publish()
    assert act("Bash", command="gh pr create --fill") == loop.Publish()
    assert act("Bash", command='git commit -m "fix"') == loop.Commit()
    assert act("Bash", command="gh run view 12 --log-failed") == loop.CiRead()
    assert act("Bash", command="./gradlew check") == loop.Check()
    assert act("Bash", command="sh check") == loop.Check()
    assert act("Bash", command="uv run pytest -q") == loop.Check()
    assert act("Bash", command="cat > src/test/OrderTest.kt <<'EOF'") == edited(
        "src/test/OrderTest.kt"
    )
    assert act("Bash", command="python3 - <<'EOF'\nPath('a.kt').write_text(s)\nEOF") == loop.Edit(())


PATCH = "*** Begin Patch\n*** Update File: src/Order.kt\n@@\n*** Add File: tests/test_order.py\n*** End Patch"


@pytest.mark.parametrize(
    ("tool", "arguments", "expected"),
    [
        # Codex: the shell is `Bash`, and file edits arrive as `apply_patch` text.
        ("apply_patch", {"command": PATCH}, ("src/Order.kt", "tests/test_order.py")),
        ("apply_patch", {"input": PATCH}, ("src/Order.kt", "tests/test_order.py")),
        # Copilot: Claude tool names with Copilot argument keys.
        ("Edit", {"path": "/work/repo/src/Order.kt", "old_str": "a"}, ("src/Order.kt",)),
        ("Write", {"path": "tools/report.py", "file_text": ""}, ("tools/report.py",)),
        # Pi: lowercase names with `path`.
        ("edit", {"path": "src/Order.kt"}, ("src/Order.kt",)),
        ("write", {"path": "tools/report.py"}, ("tools/report.py",)),
    ],
)
def test_each_host_edit_shape_names_its_paths(
    tool: str, arguments: dict[str, object], expected: tuple[str, ...]
) -> None:
    assert loop.classify(tool, arguments, ROOT) == edited(*expected)


def test_each_host_skill_load_and_shell_shape_is_recognized() -> None:
    assert act("skill", skill="tdd") == loop.SkillLoad(loop.Skill("tdd"))
    assert act("Read", path="/x/skills/tdd/SKILL.md") == loop.SkillLoad(loop.Skill("tdd"))
    assert act("read", path="/x/skills/tdd/SKILL.md") == loop.SkillLoad(loop.Skill("tdd"))
    assert act("bash", command="git commit -m x") == loop.Commit()
    assert loop.tool_arguments(PATCH) == {"input": PATCH}
    assert loop.tool_arguments(3) is None


def test_a_patch_is_governed_by_every_kind_it_touches() -> None:
    governed = loop.governing(edited("src/Order.kt", "tools/a.py", "src/Other.kt"))
    assert governed == (loop.Skill("kotlin-design-practices"), loop.Skill("python-tooling"))


def test_reads_and_writes_outside_the_work_are_observation() -> None:
    assert act("Edit", file_path="/elsewhere/notes.md") == loop.Observe()
    assert act("Bash", command="git status --short 2>&1 | head") == loop.Observe()
    assert act("Bash", command="rg quantity > /dev/null") == loop.Observe()
    assert act("Bash", command="echo hi > /tmp/scratch.txt") == loop.Observe()
    assert act("Grep", pattern="x") == loop.Observe()


def test_an_ungoverned_lap_moves_through_the_loop_with_one_card_per_entry() -> None:
    edit = edited("README.md")
    decisions, state = run(loop.State(), loop.Observe(), edit, edit)
    assert decisions[0] == loop.Allow(None)
    entered = cast("loop.Allow", decisions[1])
    assert (
        entered.context is not None
        and "Now Change" in entered.context
        and "Shape first" in entered.context
    )
    assert decisions[2] == loop.Allow(None)
    assert state.position is loop.Position.CHANGE


def test_a_governed_action_without_its_skill_is_denied_once_per_session() -> None:
    edit = edited("src/Order.kt")
    decisions, state = run(loop.State(), edit, edit)
    denied = decisions[0]
    assert isinstance(denied, loop.Deny)
    assert "`kotlin-design-practices`" in denied.reason and "retry unchanged" in denied.reason
    # The denied call never ran, so the retry is the one that enters Change.
    retried = cast("loop.Allow", decisions[1])
    assert retried.context is not None and "Now Change" in retried.context
    assert state.position is loop.Position.CHANGE


def test_a_loaded_skill_satisfies_the_gate() -> None:
    edit = edited("src/Order.kt")
    decisions, _ = run(loop.State(), loop.SkillLoad(loop.Skill("kotlin-design-practices")), edit)
    assert isinstance(decisions[1], loop.Allow)


def test_a_test_written_during_orient_is_the_check_not_the_change() -> None:
    tdd = loop.SkillLoad(loop.Skill("tdd"))
    test = edited("tests/test_slug.py")
    source = edited("tools/slug.py")
    python = loop.SkillLoad(loop.Skill("python-tooling"))
    _, state = run(loop.State(), tdd, test)
    assert state.position is loop.Position.ORIENT
    decisions, state = run(state, python, source, loop.Check())
    assert state.position is loop.Position.PROVE
    proved = cast("loop.Allow", decisions[2])
    assert proved.context is not None and "Now Prove" in proved.context


def test_a_check_before_any_edit_reproduces_and_stays_in_orient() -> None:
    decisions, state = run(
        loop.State(loop.Position.ORIENT, frozenset({loop.Skill("tdd")})), loop.Check()
    )
    assert decisions == [loop.Allow(None)]
    assert state.position is loop.Position.ORIENT


def test_an_edit_after_prove_starts_another_lap() -> None:
    loaded = frozenset({loop.Skill("python-tooling")})
    _, state = run(loop.State(loop.Position.PROVE, loaded), edited("tools/a.py"))
    assert state.position is loop.Position.CHANGE


def test_delivery_is_gated_by_its_own_skill() -> None:
    decisions, state = run(
        loop.State(loop.Position.PROVE), loop.Commit(), loop.Commit(), loop.Publish()
    )
    assert isinstance(decisions[0], loop.Deny) and "`git-change-flow`" in decisions[0].reason
    assert isinstance(decisions[1], loop.Allow)
    assert isinstance(decisions[2], loop.Deny) and "`pull-request-lifecycle`" in decisions[2].reason
    assert state.position is loop.Position.DELIVER


@pytest.mark.parametrize(
    "phase", [loop.Phase.ORIENT, loop.Phase.SHAPE, loop.Phase.CHANGE, loop.Phase.PROVE]
)
def test_each_loop_card_states_the_policy_text(phase: object) -> None:
    policy = " ".join(POLICY.read_text(encoding="utf-8").split())
    entry = loop.card(phase)
    assert f"**{entry.phase.value}**: {entry.doing}." in policy
    assert f"Done when {entry.done_when}." in policy or f"Done when {entry.done_when}" in policy


def test_every_named_skill_exists() -> None:
    named: set[str] = set()
    for kind in loop.SourceKind:
        named.update(skill.name for skill in loop.kind_skills(kind))
    for action in (loop.Check(), loop.Commit(), loop.Publish(), loop.CiRead()):
        named.update(skill.name for skill in loop.governing(action))
    for name in named:
        assert (SKILLS / name / "SKILL.md").is_file(), name


def test_command_patterns_match_the_discovery_suite() -> None:
    suite = DISCOVERY.read_text(encoding="utf-8")
    for constant, pattern in (("COMMIT", loop.COMMIT), ("PUBLISH", loop.PUBLISH)):
        found = re.search(
            rf'const {constant}: GovernedAction = {{[^}}]*pattern: "(?P<pattern>[^"]+)"', suite
        )
        assert found is not None, constant
        example = re.search(
            rf'const {constant}: GovernedAction = {{[^}}]*example: "(?P<example>(?:[^"\\]|\\.)+)"',
            suite,
        )
        assert example is not None
        assert pattern.search(json.loads(f'"{example.group("example")}"')) is not None, constant


# The host protocol, through the configured command.


def call(
    event: dict[str, object], data: Path | None, variable: str = "CLAUDE_PLUGIN_DATA"
) -> subprocess.CompletedProcess[str]:
    unset = {*loop.DATA_ENV, loop.COPILOT_DATA_ENV}
    environment = {key: value for key, value in os.environ.items() if key not in unset}
    if data is not None:
        environment[variable] = str(data)
    return subprocess.run(
        (sys.executable, str(SCRIPT)),
        input=json.dumps(event),
        text=True,
        capture_output=True,
        env=environment,
        check=False,
    )


def pre_tool(tool: str, cwd: Path, **arguments: object) -> dict[str, object]:
    return {
        "hook_event_name": "PreToolUse",
        "session_id": "s-1",
        "cwd": str(cwd),
        "tool_name": tool,
        "tool_input": arguments,
    }


def test_the_command_denies_then_allows_and_a_prompt_returns_to_orient(tmp_path: Path) -> None:
    data = tmp_path / "plugin data"
    work = tmp_path / "work dir; $(x)"
    edit = pre_tool("Edit", work, file_path=str(work / "src/Order.kt"))
    first = call(edit, data)
    assert first.returncode == 0, first.stderr
    output = cast("dict[str, dict[str, str]]", json.loads(first.stdout))["hookSpecificOutput"]
    assert output["hookEventName"] == "PreToolUse" and output["permissionDecision"] == "deny"
    second = cast("dict[str, dict[str, str]]", json.loads(call(edit, data).stdout))[
        "hookSpecificOutput"
    ]
    assert "permissionDecision" not in second and "Now Change" in second["additionalContext"]
    _ = call({"hook_event_name": "UserPromptSubmit", "session_id": "s-1", "prompt": "next"}, data)
    state = json.loads((data / "work-loop/s-1.json").read_text())
    assert state["position"] == "ORIENT" and state["reminded"] == ["kotlin-design-practices"]


def test_copilot_reads_the_decision_at_the_top_level(tmp_path: Path) -> None:
    # Copilot CLI with a PascalCase event: Claude tool names, Copilot argument keys.
    edit = pre_tool("Edit", tmp_path, path=str(tmp_path / "src/Order.kt"), old_str="a")
    first = json.loads(call(edit, tmp_path, "COPILOT_PLUGIN_DATA").stdout)
    assert first["permissionDecision"] == "deny" and "hookSpecificOutput" not in first
    assert "`kotlin-design-practices`" in first["permissionDecisionReason"]
    second = json.loads(call(edit, tmp_path, "COPILOT_PLUGIN_DATA").stdout)
    assert set(second) == {"additionalContext"} and "Now Change" in second["additionalContext"]


def test_codex_patch_and_data_variable_reach_a_decision(tmp_path: Path) -> None:
    patch = pre_tool("apply_patch", tmp_path, command=PATCH)
    output = json.loads(call(patch, tmp_path, "PLUGIN_DATA").stdout)["hookSpecificOutput"]
    assert output["permissionDecision"] == "deny"
    assert "`kotlin-design-practices`" in output["permissionDecisionReason"]


def test_clearing_the_context_forgets_loaded_skills(tmp_path: Path) -> None:
    _ = call(pre_tool("Skill", tmp_path, skill="tdd"), tmp_path)
    _ = call({"hook_event_name": "SessionStart", "session_id": "s-1", "source": "resume"}, tmp_path)
    assert json.loads((tmp_path / "work-loop/s-1.json").read_text())["loaded"] == ["tdd"]
    _ = call(
        {"hook_event_name": "SessionStart", "session_id": "s-1", "source": "compact"}, tmp_path
    )
    assert json.loads((tmp_path / "work-loop/s-1.json").read_text())["loaded"] == []


@pytest.mark.parametrize(
    "event",
    [
        {"hook_event_name": "PreToolUse", "tool_name": "Edit", "tool_input": {"file_path": "a.kt"}},
        {
            "hook_event_name": "PreToolUse",
            "session_id": "../escape",
            "tool_name": "Edit",
            "tool_input": {},
        },
        {
            "hook_event_name": "PreToolUse",
            "session_id": "s-1",
            "agent_id": "sub",
            "tool_name": "Edit",
            "tool_input": {},
        },
        {"hook_event_name": "Stop", "session_id": "s-1"},
        {
            "hook_event_name": "PreToolUse",
            "session_id": "s-1",
            "tool_name": "Edit",
            "tool_input": "not an object",
        },
    ],
)
def test_unusable_events_make_no_decision(tmp_path: Path, event: dict[str, object]) -> None:
    result = call(event, tmp_path)
    assert result.returncode == 0 and result.stdout == "{}"


def test_malformed_input_and_state_never_block(tmp_path: Path) -> None:
    environment = {**os.environ, "CLAUDE_PLUGIN_DATA": str(tmp_path)}
    garbage = subprocess.run(
        (sys.executable, str(SCRIPT)),
        input="{not json",
        text=True,
        capture_output=True,
        env=environment,
        check=False,
    )
    assert garbage.returncode == 0 and garbage.stdout == "{}"
    (tmp_path / "work-loop").mkdir()
    _ = (tmp_path / "work-loop/s-1.json").write_text("[]")
    result = call(pre_tool("Bash", tmp_path, command="ls"), tmp_path)
    assert result.returncode == 0 and result.stdout == "{}"


def test_missing_state_directory_is_named_and_allows(tmp_path: Path) -> None:
    result = call(pre_tool("Edit", tmp_path, file_path=str(tmp_path / "a.kt")), None)
    assert result.returncode == 0 and result.stdout == "{}"
    assert "MISSING_ENV" in result.stderr
