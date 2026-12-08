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
"""Work loop: keep the agent oriented in the Orient, Shape, Change, Prove loop of the agent-conduct policy.

The hook infers the phase from tool calls, because an agent that has started acting rarely
reconsiders which skill governs its next action. On `PreToolUse` it classifies the call:

- A skill load records the skill for the session.
- An edit inside the working directory enters Change, except a test edit during Orient, which
  writes the check. A check command after an edit enters Prove. A commit, push, or pull request
  command enters Deliver.
- On entering a phase, the hook adds one card: what the phase does, when it is done, what comes
  next, and the skill that governs the action.
- When an action has a governing skill that the session has not loaded, the hook denies the
  call once per session for that skill and names it. A retry proceeds, so a skill that is not
  installed or does not apply costs one round trip.

`UserPromptSubmit` returns the loop to Orient. `SessionStart` after `clear` or `compact` forgets
loaded skills, because their text left the context. State lives in the host's plugin data
directory, one file per session. Without that directory the hook makes no decision and reports
`MISSING_ENV` on stderr; a malformed event or state file never blocks a tool call.

Claude Code, Codex, and the Pi adapter share the `hookSpecificOutput` protocol. GitHub Copilot CLI
reads the decision fields at the top level; its `COPILOT_PLUGIN_DATA` variable selects that shape.
Each host names tools differently and passes its own argument keys, so ingress parses both.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import cast

STATE_VERSION = 1
COPILOT_DATA_ENV = "COPILOT_PLUGIN_DATA"
DATA_ENV = ("CLAUDE_PLUGIN_DATA", "PLUGIN_DATA")
SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
SKILL_FILE = re.compile(r"(?:^|[\s/\"'=])skills/(?P<name>[A-Za-z0-9_.-]+)/SKILL\.md")
PATH_KEYS = ("file_path", "notebook_path", "path")
PATCH_KEYS = ("patch", "input", "command")
PATCHED = re.compile(r"^\*\*\* (?:Update|Add|Delete) File: (?P<path>.+?)\s*$", re.MULTILINE)

# The command patterns match the governed actions of the discovery suite (source/evals/promptfoo/discovery.mts).
PUBLISH = re.compile(
    r"\bgit\s+push\b|\bgh(?:-axi)?\s+pr\s+(?:create|merge|ready)\b|\bgh(?:-axi)?\s+stack\s+submit\b"
)
COMMIT = re.compile(r"\bgit\s+(?:commit|switch\s+-c|checkout\s+-b|worktree\s+add|rebase)\b")
CI_READ = re.compile(r"\bgh(?:-axi)?\s+(?:run|workflow)\b|\bgh(?:-axi)?\s+pr\s+checks\b")
CHECK = re.compile(
    r"\b(?:pytest|tox|nox|slopsentral-check)\b"
    r"|\b(?:npm|pnpm|yarn)\s+(?:run\s+)?(?:test|check|verify)\b"
    r"|\bgradlew?\b[^;&|]*\b(?:test|check|build)\b"
    r"|\b(?:cargo|go)\s+test\b|\bmake\s+(?:test|check)\b|\bnode\s+--test\b"
    r"|\bmise\s+run\s+(?:test|check)\b|(?:^|[\s;&|])(?:sh\s+)?(?:\./)?check(?:\s|$)"
)
REDIRECT = re.compile(r"(?<![0-9&>])>>?\s*(?P<path>[^\s;&|<>()]+)")
TEE = re.compile(r"\btee\s+(?:-a\s+)?(?P<path>[^\s;&|<>()-][^\s;&|<>()]*)")
IN_PLACE = re.compile(
    r"\bsed\s+(?:-[a-zA-Z]*i|--in-place)\b|\bperl\s+-[a-z0-9]*i|\.write_text\(|\bopen\([^)]*['\"][wa]"
)
TEST_PATH = re.compile(
    r"(?:Test\.kts?|_test\.py|(?:^|/)test_[^/]*\.py|\.test\.m?[jt]sx?|_test\.go)$"
)


class HookEvent(StrEnum):
    SESSION_START = "SessionStart"
    USER_PROMPT_SUBMIT = "UserPromptSubmit"
    PRE_TOOL_USE = "PreToolUse"


def hook_event(value: object) -> HookEvent | None:
    """The closed event set this hook handles; any other value is None."""
    return next((event for event in HookEvent if event.value == value), None)


class Host(StrEnum):
    """The output protocol of the host that ran the hook."""

    HOOK_SPECIFIC = "HOOK_SPECIFIC"
    COPILOT = "COPILOT"


class Tool(StrEnum):
    """The tool families the loop observes."""

    SKILL = "SKILL"
    READ = "READ"
    EDIT = "EDIT"
    SHELL = "SHELL"


def tool_family(name: str) -> Tool | None:
    """Claude Code, Codex, Copilot (`skill` keeps its runtime name), and Pi tool names."""
    if name in {"Skill", "skill"}:
        return Tool.SKILL
    if name in {"Read", "read", "view"}:
        return Tool.READ
    if name in {
        "Edit",
        "Write",
        "MultiEdit",
        "NotebookEdit",
        "apply_patch",
        "edit",
        "write",
        "create",
        "str_replace_editor",
    }:
        return Tool.EDIT
    if name in {"Bash", "bash"}:
        return Tool.SHELL
    return None


class SourceKind(StrEnum):
    WORKFLOW = "WORKFLOW"
    TEST = "TEST"
    KOTLIN = "KOTLIN"
    PYTHON = "PYTHON"
    PKL = "PKL"
    UNGOVERNED = "UNGOVERNED"


def source_kind(path: PurePosixPath) -> SourceKind:
    """Parse an edited path into the source kinds a skill governs. The checks run in precedence order."""
    text = path.as_posix()
    if ".github/workflows/" in f"/{text}":
        return SourceKind.WORKFLOW
    if TEST_PATH.search(text) is not None:
        return SourceKind.TEST
    if path.suffix in {".kt", ".kts"}:
        return SourceKind.KOTLIN
    if path.suffix == ".py":
        return SourceKind.PYTHON
    if path.suffix == ".pkl":
        return SourceKind.PKL
    return SourceKind.UNGOVERNED


def kind_skills(kind: SourceKind) -> tuple[Skill, ...]:
    match kind:
        case SourceKind.WORKFLOW:
            return (Skill("github-ci-operations"),)
        case SourceKind.TEST:
            return (Skill("tdd"),)
        case SourceKind.KOTLIN:
            return (Skill("kotlin-design-practices"),)
        case SourceKind.PYTHON:
            return (Skill("python-tooling"),)
        case SourceKind.PKL:
            return (Skill("pkl-engineering"),)
        case SourceKind.UNGOVERNED:
            return ()


class Phase(StrEnum):
    ORIENT = "Orient"
    SHAPE = "Shape"
    CHANGE = "Change"
    PROVE = "Prove"
    DELIVER = "Deliver"


class Position(StrEnum):
    """The phases the hook can observe. Shape is a decision, not a tool call, so Change carries it."""

    ORIENT = "ORIENT"
    CHANGE = "CHANGE"
    PROVE = "PROVE"
    DELIVER = "DELIVER"


@dataclass(frozen=True, slots=True)
class Card:
    phase: Phase
    doing: str
    done_when: str
    next_step: str


def card(phase: Phase) -> Card:
    """The policy text for each phase. The loop phases must match source/instructions/agent-conduct.md."""
    match phase:
        case Phase.ORIENT:
            return Card(
                phase,
                "read, reproduce, or state the claim",
                "one observable check exists: a failing test, a command, a CI run, or an evidence target",
                "Shape, or Change when no contract changes",
            )
        case Phase.SHAPE:
            return Card(
                phase,
                "settle invariants, types, and boundaries",
                "the illegal state cannot be written, or a changed signature makes the compiler list the remaining work",
                "Change",
            )
        case Phase.CHANGE:
            return Card(
                phase,
                "edit by following compiler errors",
                "it compiles and the diff does only what the contract requires",
                "Prove",
            )
        case Phase.PROVE:
            return Card(
                phase,
                "run the Orient check and characterize the change",
                "each check is reported as passed or failed",
                "Orient when it finds more work, otherwise deliver",
            )
        case Phase.DELIVER:
            return Card(
                phase,
                "commit, push, or follow checks under the repository's delivery policy",
                "the change is delivered and its checks are reported",
                "Orient for the next task",
            )


def phase_of(position: Position) -> Phase:
    match position:
        case Position.ORIENT:
            return Phase.ORIENT
        case Position.CHANGE:
            return Phase.CHANGE
        case Position.PROVE:
            return Phase.PROVE
        case Position.DELIVER:
            return Phase.DELIVER


@dataclass(frozen=True, slots=True, order=True)
class Skill:
    name: str


@dataclass(frozen=True, slots=True)
class SkillLoad:
    skill: Skill


@dataclass(frozen=True, slots=True)
class Edit:
    """The edited paths inside the working directory; empty when a command hides its target."""

    paths: tuple[PurePosixPath, ...]


@dataclass(frozen=True, slots=True)
class Check:
    pass


@dataclass(frozen=True, slots=True)
class Commit:
    pass


@dataclass(frozen=True, slots=True)
class Publish:
    pass


@dataclass(frozen=True, slots=True)
class CiRead:
    pass


@dataclass(frozen=True, slots=True)
class Observe:
    pass


Action = SkillLoad | Edit | Check | Commit | Publish | CiRead | Observe


@dataclass(frozen=True, slots=True)
class State:
    position: Position = Position.ORIENT
    loaded: frozenset[Skill] = field(default_factory=frozenset)
    reminded: frozenset[Skill] = field(default_factory=frozenset)


@dataclass(frozen=True, slots=True)
class Allow:
    context: str | None


@dataclass(frozen=True, slots=True)
class Deny:
    reason: str


Decision = Allow | Deny


def skill_name(value: str) -> Skill:
    """A plugin skill loads as `plugin:skill`; the bare name identifies it across plugins."""
    return Skill(value[value.rfind(":") + 1 :])


def governing(action: Action) -> tuple[Skill, ...]:
    """The skills that govern an action. An empty tuple means no skill governs it."""
    match action:
        case SkillLoad() | Observe():
            return ()
        case Edit(paths):
            return tuple(dict.fromkeys(s for path in paths for s in kind_skills(source_kind(path))))
        case Check():
            return (Skill("tdd"),)
        case Commit():
            return (Skill("git-change-flow"),)
        case Publish():
            return (Skill("pull-request-lifecycle"),)
        case CiRead():
            return (Skill("github-ci-operations"),)


def advance(position: Position, action: Action) -> Position:
    match action:
        case SkillLoad() | Observe() | CiRead():
            return position
        case Edit(paths) if (
            position is Position.ORIENT
            and bool(paths)
            and all(source_kind(path) is SourceKind.TEST for path in paths)
        ):
            # Writing the check is Orient's own output.
            return Position.ORIENT
        case Edit():
            return Position.CHANGE
        case Check():
            match position:
                case Position.CHANGE:
                    return Position.PROVE
                case Position.ORIENT | Position.PROVE | Position.DELIVER:
                    return position
        case Commit() | Publish():
            return Position.DELIVER


def render(phase: Phase) -> str:
    entry = card(phase)
    return (
        f"{entry.phase.value}: {entry.doing}. Done when {entry.done_when}. Next: {entry.next_step}."
    )


def entry_card(position: Position, skills: tuple[Skill, ...]) -> str:
    lines = [f"Work loop. Now {render(phase_of(position))}"]
    if position is Position.CHANGE:
        lines.append(f"If a contract changes, Shape first. {render(Phase.SHAPE)}")
    if skills:
        lines.append(
            "Skill for this action: " + ", ".join(f"`{skill.name}`" for skill in skills) + "."
        )
    return "\n".join(lines)


def decide(state: State, action: Action) -> tuple[Decision, State]:
    """The decision for one tool call and the state after it. A denied call does not advance the phase."""
    if isinstance(action, SkillLoad):
        return Allow(None), State(state.position, state.loaded | {action.skill}, state.reminded)
    skills = governing(action)
    unloaded = bool(skills) and state.loaded.isdisjoint(skills)
    target = advance(state.position, action)
    if unloaded and not state.reminded.issuperset(skills):
        named = ", ".join(f"`{skill.name}`" for skill in skills)
        reason = (
            f"{entry_card(target, skills)}\n"
            f"The skill that governs this action is not loaded: {named}. Load it, then retry. "
            "If it is not installed or does not apply, retry unchanged; this reminder appears once per session."
        )
        return Deny(reason), State(state.position, state.loaded, state.reminded | set(skills))
    context = entry_card(target, skills) if target is not state.position else None
    return Allow(context), State(target, state.loaded, state.reminded)


def under(root: Path | None, name: str) -> PurePosixPath | None:
    """The path relative to the working directory, or None when it falls outside it."""
    if root is None:
        return None
    path = Path(name) if Path(name).is_absolute() else root / name
    normalized = Path(os.path.normpath(path))
    try:
        return PurePosixPath(normalized.relative_to(root).as_posix())
    except ValueError:
        return None


def shell_edit(command: str, root: Path | None) -> Action:
    for pattern in (REDIRECT, TEE):
        for match in pattern.finditer(command):
            path = under(root, match.group("path"))
            if path is not None:
                return Edit((path,))
    if IN_PLACE.search(command):
        return Edit(())
    return Observe()


def named_paths(arguments: dict[str, object]) -> list[str]:
    """Target paths from path arguments and from `apply_patch` text (Codex and Copilot)."""
    named = [value for key in PATH_KEYS if isinstance(value := arguments.get(key), str)]
    for key in PATCH_KEYS:
        value = arguments.get(key)
        if isinstance(value, str):
            named.extend(match.group("path") for match in PATCHED.finditer(value))
    return named


def shell_action(command: str, root: Path | None) -> Action:
    found = SKILL_FILE.search(command)
    if found:
        return SkillLoad(Skill(found.group("name")))
    if PUBLISH.search(command):
        return Publish()
    if COMMIT.search(command):
        return Commit()
    if CI_READ.search(command):
        return CiRead()
    if CHECK.search(command):
        return Check()
    return shell_edit(command, root)


def classify(tool: str, arguments: dict[str, object], root: Path | None) -> Action:
    match tool_family(tool):
        case None:
            return Observe()
        case Tool.SKILL:
            name = arguments.get("skill", arguments.get("name"))
            return SkillLoad(skill_name(name)) if isinstance(name, str) and name else Observe()
        case Tool.READ:
            found = next(
                (hit for target in named_paths(arguments) if (hit := SKILL_FILE.search(target))),
                None,
            )
            return SkillLoad(Skill(found.group("name"))) if found else Observe()
        case Tool.EDIT:
            paths = tuple(
                dict.fromkeys(
                    path
                    for name in named_paths(arguments)
                    if (path := under(root, name)) is not None
                )
            )
            return Edit(paths) if paths else Observe()
        case Tool.SHELL:
            command = arguments.get("command")
            return shell_action(command, root) if isinstance(command, str) else Observe()


def tool_arguments(raw: object) -> dict[str, object] | None:
    """Tool input as an object. Copilot passes freeform `apply_patch` text as a bare string."""
    if isinstance(raw, dict):
        return cast("dict[str, object]", raw)
    if isinstance(raw, str):
        return {"input": raw}
    return None


def parse_state(raw: object) -> State:
    if not isinstance(raw, dict):
        return State()
    record = cast("dict[str, object]", raw)
    if record.get("version") != STATE_VERSION:
        return State()
    position = record.get("position")
    loaded = record.get("loaded")
    reminded = record.get("reminded")
    if (
        position not in Position.__members__
        or not isinstance(loaded, list)
        or not isinstance(reminded, list)
    ):
        return State()
    names = cast("list[object]", loaded)
    shown = cast("list[object]", reminded)
    return State(
        Position[cast("str", position)],
        frozenset(Skill(name) for name in names if isinstance(name, str)),
        frozenset(Skill(name) for name in shown if isinstance(name, str)),
    )


def encode_state(state: State) -> dict[str, object]:
    return {
        "version": STATE_VERSION,
        "position": state.position.name,
        "loaded": sorted(skill.name for skill in state.loaded),
        "reminded": sorted(skill.name for skill in state.reminded),
    }


def read_state(path: Path) -> State:
    try:
        return parse_state(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return State()


def write_state(path: Path, state: State) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    _ = temporary.write_text(json.dumps(encode_state(state)), encoding="utf-8")
    _ = temporary.replace(path)


def host_data(environ: dict[str, str]) -> tuple[Host, Path] | None:
    """The host protocol and its plugin data directory. Copilot's own variable takes precedence."""
    copilot = environ.get(COPILOT_DATA_ENV)
    if copilot and Path(copilot).is_absolute():
        return Host.COPILOT, Path(copilot)
    for name in DATA_ENV:
        value = environ.get(name)
        if value and Path(value).is_absolute():
            return Host.HOOK_SPECIFIC, Path(value)
    return None


def respond(
    host: Host, event: dict[str, object], state: State
) -> tuple[dict[str, object] | None, State]:
    match hook_event(event.get("hook_event_name")):
        case None:
            return None, state
        case HookEvent.SESSION_START if event.get("source") in {"clear", "compact"}:
            # The loaded skills' text left the context.
            return None, State()
        case HookEvent.SESSION_START:
            return None, state
        case HookEvent.USER_PROMPT_SUBMIT:
            return None, State(Position.ORIENT, state.loaded, state.reminded)
        case HookEvent.PRE_TOOL_USE:
            tool = event.get("tool_name")
            arguments = tool_arguments(event.get("tool_input"))
            if not isinstance(tool, str) or arguments is None:
                return None, state
            cwd = event.get("cwd")
            root = Path(cwd) if isinstance(cwd, str) and Path(cwd).is_absolute() else None
            decision, after = decide(state, classify(tool, arguments, root))
            return host_output(host, decision), after


def host_output(host: Host, decision: Decision) -> dict[str, object] | None:
    match decision:
        case Allow(None):
            return None
        case Allow(context):
            match host:
                case Host.HOOK_SPECIFIC:
                    return {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "additionalContext": context,
                        }
                    }
                case Host.COPILOT:
                    return {"additionalContext": context}
        case Deny(reason):
            match host:
                case Host.HOOK_SPECIFIC:
                    return {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "permissionDecision": "deny",
                            "permissionDecisionReason": reason,
                        }
                    }
                case Host.COPILOT:
                    return {"permissionDecision": "deny", "permissionDecisionReason": reason}


def run(text: str, environ: dict[str, str]) -> dict[str, object] | None:
    """The host output for one hook input. Every failure here allows the call and makes no decision."""
    try:
        event = json.loads(text or "{}")
    except json.JSONDecodeError:
        return None
    if not isinstance(event, dict):
        return None
    record = cast("dict[str, object]", event)
    session = record.get("session_id")
    # A subagent has its own context and skill listing; the loop follows the main agent.
    if not isinstance(session, str) or not SESSION_ID.match(session) or record.get("agent_id"):
        return None
    found = host_data(environ)
    if found is None:
        print(
            "work-loop: MISSING_ENV: set COPILOT_PLUGIN_DATA, CLAUDE_PLUGIN_DATA, or PLUGIN_DATA "
            "to a directory for loop state",
            file=sys.stderr,
        )
        return None
    host, data = found
    path = data / "work-loop" / f"{session}.json"
    output, after = respond(host, record, read_state(path))
    try:
        write_state(path, after)
    except OSError as error:
        print(f"work-loop: STATE_UNWRITABLE: {path}: {error}", file=sys.stderr)
        return None
    return output


def main() -> int:
    # Every host reads `{}` as no decision; the Pi adapter rejects empty output.
    json.dump(run(sys.stdin.read(), dict(os.environ)) or {}, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
