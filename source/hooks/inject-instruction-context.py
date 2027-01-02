#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = []
# [tool.uv]
# no-build = true
# required-version = ">=0.11.32"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Read canonical bundled policy; emit SessionStart context without writes.

With `--user-instructions`, append the user's private instruction file when it exists:
`$SLOPSENTRAL_USER_INSTRUCTIONS`, else `$XDG_CONFIG_HOME/slopsentral/instructions.md`
(default `~/.config/slopsentral/instructions.md`). The file stays outside any package.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import TypeGuard


# A read bound. GitHub Copilot puts the whole first prompt in `initial_prompt` and documents no limit
# (https://docs.github.com/en/copilot/reference/hooks-reference#sessionstart). A prompt of one
# million tokens has about 4 MB, at 4 bytes per token.
MAX_EVENT_BYTES = 16 * 1024 * 1024
# One limit holds on every host that runs this hook. Over a host's cap, the model sees a preview.
# - Codex keeps about 2,500 tokens by default, at 4 bytes per token
#   (https://developers.openai.com/codex/hooks, section "Large hook output").
# - Claude Code keeps 10,000 characters (https://code.claude.com/docs/en/hooks).
#   Text never has more UTF-16 units than UTF-8 bytes, so the byte limit implies this cap.
MAX_CONTEXT_BYTES = 10_000
# Read bounds only; MAX_CONTEXT_BYTES decides what is delivered.
MAX_POLICY_BYTES = 32 * 1024
MAX_USER_BYTES = 8 * 1024
USER_HEADING = "## User instructions"
# What a loader removes from the text of a policy file or of the user file, in this order:
# 1. One U+FEFF, the byte order mark, when the file starts with it.
# 2. Every character of EDGE_CHARACTERS at the start and at the end.
# Every other character stays, such as a second U+FEFF and U+001C to U+001F.
# EDGE_CHARACTERS lists the characters with the Unicode property White_Space.
# inject-instruction-context.py and instruction-context.mjs state this rule in the same words,
# because the trim functions of their languages remove different characters.
BYTE_ORDER_MARK = "\ufeff"
EDGE_CHARACTERS = (
    "\u0009\u000a\u000b\u000c\u000d\u0020\u0085\u00a0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)


class InstructionName(str, Enum):
    KOTLIN_ENGINEERING = "kotlin-engineering"
    API_CONTRACT_DESIGN = "api-contract-design"
    AGENT_CONDUCT = "agent-conduct"
    TYPE_DRIVEN_DESIGN = "type-driven-design"


class SessionSource(str, Enum):
    """Every source that a host documents. Each one delivers the same context.

    Claude Code and Codex send all of them except `new`. GitHub Copilot sends `startup`,
    `resume`, and `new`
    (https://docs.github.com/en/copilot/reference/hooks-reference#sessionstart).
    """

    STARTUP = "startup"
    RESUME = "resume"
    CLEAR = "clear"
    COMPACT = "compact"
    FORK = "fork"
    NEW = "new"


class HostFamily(Enum):
    """The hosts that read one output form. Only `host_family` decides it."""

    # Claude Code, Codex and Pi read `hookSpecificOutput.additionalContext`.
    NESTED_CONTEXT = "nested-context"
    # GitHub Copilot reads only a top-level `additionalContext`. Codex rejects that key.
    COPILOT = "copilot"


class FailureCode(str, Enum):
    INVALID_SELECTION = "INVALID_SELECTION"
    INVALID_EVENT = "INVALID_EVENT"
    UNKNOWN_HOST = "UNKNOWN_HOST"
    EVENT_TOO_LARGE = "EVENT_TOO_LARGE"
    POLICY_UNAVAILABLE = "POLICY_UNAVAILABLE"
    POLICY_ESCAPES_ROOT = "POLICY_ESCAPES_ROOT"
    INVALID_POLICY = "INVALID_POLICY"
    CONTEXT_TOO_LARGE = "CONTEXT_TOO_LARGE"


@dataclass(frozen=True)
class PluginRoot:
    """The plugin that holds this script. Only `plugin_root` builds one."""

    path: Path


@dataclass(frozen=True)
class Failure:
    code: FailureCode


@dataclass(frozen=True)
class Selection:
    names: tuple[InstructionName, ...]
    user: bool = False


@dataclass(frozen=True)
class SessionStart:
    host: HostFamily
    source: SessionSource


@dataclass(frozen=True)
class Policy:
    name: InstructionName
    text: str


@dataclass(frozen=True)
class Context:
    text: str
    policies: tuple[Policy, ...]
    user: Path | None = None
    warning: str | None = None


@dataclass(frozen=True)
class Answer:
    """What the host observes: both output streams and the exit code."""

    stdout: tuple[str, ...]
    stderr: tuple[str, ...]
    exit_code: int


def select(arguments: list[str]) -> Selection | Failure:
    user = "--user-instructions" in arguments
    if arguments.count("--user-instructions") > 1:
        return Failure(FailureCode.INVALID_SELECTION)
    arguments = [a for a in arguments if a != "--user-instructions"]
    selection = select_names(arguments)
    return Selection(selection.names, user) if isinstance(selection, Selection) else selection


def select_names(arguments: list[str]) -> Selection | Failure:
    if not arguments or len(arguments) % 2:
        return Failure(FailureCode.INVALID_SELECTION)
    names: list[InstructionName] = []
    for option, value in zip(arguments[::2], arguments[1::2], strict=True):
        if option != "--instruction":
            return Failure(FailureCode.INVALID_SELECTION)
        try:
            name = InstructionName(value)
        except ValueError:
            return Failure(FailureCode.INVALID_SELECTION)
        if name in names:
            return Failure(FailureCode.INVALID_SELECTION)
        names.append(name)
    return Selection(tuple(names))


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    # Every value comes from `json.loads`, so its keys are strings.
    return isinstance(value, dict)


def host_family(event: dict[str, object]) -> HostFamily | Failure:
    """The family that sent a SessionStart payload.

    Claude Code and Codex document `transcript_path`, which Codex can set to null. The extension
    of xchg sends it on Pi. That key
    alone selects their family, so these hosts keep their context when they add a field.
    GitHub Copilot documents a `timestamp` string and no `transcript_path`. If Copilot adds
    `transcript_path`, it gets the nested form and loses the context. That is the smaller harm.
    An environment variable is no sign: a session inherits the variables of the host that
    started it.
    """
    match ("transcript_path" in event, isinstance(event.get("timestamp"), str)):
        case (True, True) | (True, False):
            return HostFamily.NESTED_CONTEXT
        case (False, True):
            return HostFamily.COPILOT
        case (False, False):
            return Failure(FailureCode.UNKNOWN_HOST)


def parse_event(raw: bytes) -> SessionStart | Failure:
    if len(raw) > MAX_EVENT_BYTES:
        return Failure(FailureCode.EVENT_TOO_LARGE)
    try:
        event = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return Failure(FailureCode.INVALID_EVENT)
    if not is_object(event) or event.get("hook_event_name") != "SessionStart":
        return Failure(FailureCode.INVALID_EVENT)
    session = event.get("session_id")
    if not isinstance(session, str) or not session.strip():
        return Failure(FailureCode.INVALID_EVENT)
    try:
        source = SessionSource(event.get("source"))
    except (ValueError, TypeError):
        return Failure(FailureCode.INVALID_EVENT)
    host = host_family(event)
    return host if isinstance(host, Failure) else SessionStart(host, source)


def plugin_root(script: Path) -> PluginRoot:
    """The root of the plugin that ships `script` as `<root>/hooks/<script>`.

    Hosts name this directory in different variables, so the script reads none of them.
    Symlinks stay unresolved: a linked script belongs to the plugin whose path the host ran.
    `normpath` removes `..` with the name before it, also when that name is a symlink. The
    system would go to the parent of the link's target. No shipped hook command has a `..`.
    """
    return PluginRoot(Path(os.path.normpath(script.absolute())).parent.parent)


def file_text(raw: bytes) -> str:
    """The text that a file delivers. Raises UnicodeDecodeError when `raw` is not UTF-8."""
    return raw.decode("utf-8").removeprefix(BYTE_ORDER_MARK).strip(EDGE_CHARACTERS)


def read_policy(root: PluginRoot, name: InstructionName) -> Policy | Failure:
    file = root.path / "instructions" / f"{name.value}.md"
    try:
        if not file.resolve().is_relative_to(root.path.resolve()):
            return Failure(FailureCode.POLICY_ESCAPES_ROOT)
        with file.open("rb") as stream:
            raw = stream.read(MAX_POLICY_BYTES + 1)
    except (OSError, RuntimeError):
        return Failure(FailureCode.POLICY_UNAVAILABLE)
    if len(raw) > MAX_POLICY_BYTES:
        return Failure(FailureCode.CONTEXT_TOO_LARGE)
    try:
        text = file_text(raw)
    except UnicodeDecodeError:
        return Failure(FailureCode.INVALID_POLICY)
    if not text:
        return Failure(FailureCode.INVALID_POLICY)
    return Policy(name, text)


def context_bytes(text: str) -> int:
    """The size that MAX_CONTEXT_BYTES limits: the length in UTF-8 bytes."""
    return len(text.encode("utf-8"))


def compose(policies: tuple[Policy, ...]) -> Context | Failure:
    text = "\n\n".join(policy.text for policy in policies)
    if context_bytes(text) > MAX_CONTEXT_BYTES:
        return Failure(FailureCode.CONTEXT_TOO_LARGE)
    return Context(text, policies)


def deliver(root: PluginRoot, selection: Selection) -> Context | Failure:
    policies: list[Policy] = []
    for name in selection.names:
        policy = read_policy(root, name)
        if isinstance(policy, Failure):
            return policy
        policies.append(policy)
    context = compose(tuple(policies))
    if isinstance(context, Failure) or not selection.user:
        return context
    return with_user_instructions(context, user_instructions_path(os.environ))


def user_instructions_path(environ: Mapping[str, str]) -> Path | None:
    """The private user file: $SLOPSENTRAL_USER_INSTRUCTIONS, else the XDG config location."""
    explicit = environ.get("SLOPSENTRAL_USER_INSTRUCTIONS")
    if explicit:
        return Path(explicit) if Path(explicit).is_absolute() else None
    config = environ.get("XDG_CONFIG_HOME") or (
        str(Path(environ["HOME"]) / ".config") if environ.get("HOME") else None
    )
    if not config or not Path(config).is_absolute():
        return None
    return Path(config) / "slopsentral" / "instructions.md"


def with_user_instructions(context: Context, path: Path | None) -> Context:
    """Append the optional private user file. A missing file adds nothing; a bad one warns.

    A file that would push the context over MAX_CONTEXT_BYTES is skipped whole, with a
    warning, so the host never replaces the bundled policy with a truncated preview.
    """
    if path is None or not path.exists():
        return context
    reason = None
    text = ""
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_USER_BYTES + 1)
        if len(raw) > MAX_USER_BYTES:
            reason = f"larger than {MAX_USER_BYTES} bytes"
        else:
            text = file_text(raw)
    except UnicodeDecodeError:
        reason = "not UTF-8 text"
    except OSError:
        reason = "unreadable"
    if reason is not None:
        # instruction-context.mjs reports the same text for Amp.
        warning = f"User instructions at {path} were not delivered: {reason}"
        return Context(context.text, context.policies, None, warning)
    if not text:
        return context
    combined = f"{context.text}\n\n{USER_HEADING}\n\n{text}"
    size = context_bytes(combined)
    if size > MAX_CONTEXT_BYTES:
        reason = f"CONTEXT_OVER_LIMIT, {size} bytes with the bundled policy; the limit is {MAX_CONTEXT_BYTES} bytes"
        warning = f"User instructions at {path} were not delivered: {reason}"
        return Context(context.text, context.policies, None, warning)
    return Context(combined, context.policies, path)


def failure_text(failure: Failure) -> str:
    return (
        f"Instruction context unavailable: {failure.code.value}. Required policy was not delivered."
    )


def failure_evidence(failure: Failure) -> str:
    return json.dumps({"type": "INSTRUCTION_CONTEXT_FAILED", "code": failure.code.value})


def context_evidence(context: Context) -> str:
    return json.dumps(
        {
            "type": "INSTRUCTION_CONTEXT_EMITTED",
            "instructions": [policy.name.value for policy in context.policies],
            "userInstructions": None if context.user is None else str(context.user),
            "bytes": context_bytes(context.text),
            "sha256": hashlib.sha256(context.text.encode("utf-8")).hexdigest(),
        }
    )


def stop_object(failure: Failure) -> str:
    reason = failure_text(failure)
    output = {"continue": False, "stopReason": reason, "systemMessage": reason}
    return json.dumps(output, ensure_ascii=False)


def answer_unknown_host(failure: Failure) -> Answer:
    """A failure before the host is known: the stop object, and its text for other hosts."""
    return Answer((stop_object(failure),), (failure_text(failure), failure_evidence(failure)), 0)


def answer_nested(result: Context | Failure) -> Answer:
    match result:
        case Failure():
            return Answer((stop_object(result),), (failure_evidence(result),), 0)
        case Context():
            output: dict[str, object] = {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": result.text,
                }
            }
            if result.warning:
                output["systemMessage"] = result.warning
            return Answer((json.dumps(output, ensure_ascii=False),), (context_evidence(result),), 0)


def answer_copilot(result: Context | Failure) -> Answer:
    """Copilot ignores the stop object. It shows stderr to the user when a hook exits with 2."""
    match result:
        case Failure():
            return Answer((), (failure_text(result),), 2)
        case Context():
            output = json.dumps({"additionalContext": result.text}, ensure_ascii=False)
            warning = (result.warning,) if result.warning else ()
            return Answer((output,), (*warning, context_evidence(result)), 0)


def answer(host: HostFamily, result: Context | Failure) -> Answer:
    match host:
        case HostFamily.NESTED_CONTEXT:
            return answer_nested(result)
        case HostFamily.COPILOT:
            return answer_copilot(result)


def respond(arguments: list[str]) -> Answer:
    selection = select(arguments)
    if isinstance(selection, Failure):
        return answer_unknown_host(selection)
    event = parse_event(sys.stdin.buffer.read(MAX_EVENT_BYTES + 1))
    if isinstance(event, Failure):
        return answer_unknown_host(event)
    return answer(event.host, deliver(plugin_root(Path(__file__)), selection))


def main() -> int:
    response = respond(sys.argv[1:])
    for line in response.stdout:
        print(line)
    for line in response.stderr:
        print(line, file=sys.stderr)
    return response.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
