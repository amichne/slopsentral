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
"""PreToolUse guard: deny shell commands that rewrite files outside temporary directories.

Agents change files with the host's file-edit tool so each change stays reviewable.
Writes under a temporary directory stay allowed: shell redirection, `tee`, and
Python writes into `/tmp`, `/private/tmp`, `/var/folders`, or `$TMPDIR`.

The guard follows the command the way the shell would for the cases agents use:
variables assigned in the same command, `cd` targets (including `cd $_` after
`mkdir`), and the working directory the host supplies. A path whose directory
cannot be resolved is treated as a repository path. In-place stream editors
(`sed -i`, `perl -i`) are always denied.
"""

from __future__ import annotations

import json
import os
import posixpath
import re
import sys
from dataclasses import dataclass, field
from typing import cast

# Paths are classified against these roots; the guard never creates files in them.
TEMP_ROOTS = ("/tmp", "/private/tmp", "/var/folders", "/private/var/folders", "/dev")  # noqa: S108
SHELL_TOOLS = {"Bash", "shell", "exec_command", "functions.exec_command"}
REMEDY = (
    "Change files outside temporary directories with the Edit or Write tool, not sed -i, "
    "perl -i, shell redirection, tee, or Python writes. Shell and Python writes into /tmp, "
    "/private/tmp, /var/folders, or $TMPDIR stay allowed: name the temporary path directly "
    "or through a variable assigned in the same command. git mv and git rm are fine."
)
UNRESOLVED = "\0"


@dataclass
class Shell:
    """The shell state a command builds up as it runs."""

    cwd: str | None
    home: str
    tmpdir: str
    variables: dict[str, str] = field(default_factory=dict[str, str])

    def expand(self, word: str) -> str:
        """Expand `~` and variables; an unknown variable becomes UNRESOLVED and stops expansion."""
        word = word.strip("'\"")
        if word == "~" or word.startswith("~/"):
            word = self.home + word[1:]

        def value(name: str) -> str:
            known = {"HOME": self.home, "TMPDIR": self.tmpdir, "PWD": self.cwd or UNRESOLVED}
            return self.variables.get(name, known.get(name, UNRESOLVED))

        word = re.sub(r"\$\(\s*mktemp\b[^)]*\)", self.tmpdir.rstrip("/") + "/mktemp", word)
        word = re.sub(r"\$\{(\w+)\}|\$(\w+|_)", lambda m: value(m.group(1) or m.group(2)), word)
        if "$(" in word or "`" in word:
            word = word[: word.find("$(") if "$(" in word else word.find("`")] + UNRESOLVED
        return word

    def absolute(self, word: str) -> str | None:
        """Return the absolute path a word names, or None when its directory is unknown."""
        expanded = self.expand(word)
        known, _, _ = expanded.partition(UNRESOLVED)
        if not known.startswith("/"):
            if self.cwd is None or (UNRESOLVED in expanded and not known):
                return None
            known = posixpath.join(self.cwd, known)
        if UNRESOLVED in expanded:
            # Only the directory part before the unknown variable is trustworthy.
            known = known if known.endswith("/") else posixpath.dirname(known) + "/"
        return posixpath.normpath(known) + ("/" if known.endswith("/") else "")


def temporary(path: str | None, tmpdir: str) -> bool:
    if path is None:
        return False
    roots = (*TEMP_ROOTS, tmpdir.rstrip("/")) if tmpdir else TEMP_ROOTS
    return any(path == root or path.startswith(root + "/") for root in roots if root)


def without_heredocs(command: str) -> str:
    lines, i = command.split("\n"), 0
    out: list[str] = []
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        marker = re.search(r"<<-?\s*['\"]?(\w+)['\"]?", line)
        if marker:
            while i < len(lines) and lines[i].strip() != marker.group(1):
                i += 1
            i += 1
    return "\n".join(out)


def inline_python(command: str) -> str:
    """Python source the command runs now: `python - <<EOF` bodies and `python -c` strings.

    A heredoc saved to a file is not run by this command, so its writes are not checked here.
    """
    lines, i = command.split("\n"), 0
    code: list[str] = []
    while i < len(lines):
        line = lines[i]
        i += 1
        marker = re.search(r"<<-?\s*['\"]?(\w+)['\"]?", line)
        if not marker:
            continue
        body: list[str] = []
        while i < len(lines) and lines[i].strip() != marker.group(1):
            body.append(lines[i])
            i += 1
        i += 1
        if re.search(r"\bpython3?\b[^<]*<<", line):
            code.extend(body)
    code.extend(
        m.group(2)
        for m in re.finditer(
            r"\bpython3?\b(?:\s+-\w+)*\s+-c\s+(['\"])(.*?)(?<!\\)\1", command, re.DOTALL
        )
    )
    return "\n".join(code)


PLACEHOLDER = re.compile("\x01(\\d+)\x02")


def shell_syntax(command: str) -> tuple[str, list[str]]:
    """Drop heredoc bodies and replace quoted strings with indexed placeholders.

    A quoted single path-like word stays inline. Any other quoted string becomes a
    placeholder, so its contents create no events (`echo "a > b"` is not a redirect)
    while a quoted target such as `> "src/my file.txt"` can still be resolved.
    """
    literals: list[str] = []

    def keep(match: re.Match[str]) -> str:
        quoted = match.group(0)
        inner = quoted[1:-1]
        if re.fullmatch(r"[\w./${}~@+:=-]+", inner):
            return inner
        literals.append(inner.replace('\\"', '"') if quoted.startswith('"') else inner)
        return f"\x01{len(literals) - 1}\x02"

    text = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", keep, without_heredocs(command))
    return text, literals


EVENTS = re.compile(
    r"(?P<assign>(?:^|(?<=[\s;&|(]))(?:export\s+)?(?P<name>[A-Za-z_]\w*)="
    r"(?P<value>(?:\$\([^)]*\)|[^\s;&|)<>])*))"
    r"|(?P<cd>(?:^|(?<=[\s;&|(]))cd(?:\s+(?P<dir>[^\s;&|)<>]+))?(?=\s|$|[;&|)]))"
    r"|(?P<mkdir>(?:^|(?<=[\s;&|(]))mkdir(?:\s+-\w+)*(?P<made>(?:\s+[^\s;&|)<>-][^\s;&|)<>]*)+))"
    r"|(?P<redirect>(?<![<>=-])(?:\d|&)?>{1,2}\|?\s*(?P<written>[^\s;&|)<>]+))"
    r"|(?P<tee>(?:^|(?<=[\s|]))tee(?:\s+-a)?\s+(?P<teed>[^\s;&|)<>]+))"
    r"|(?P<python>(?:^|(?<=[\s;&|(]))python3?\b)"
    # Subshells and command substitutions keep their cd and assignments to themselves.
    r"|(?P<open>\$\(|(?:^|(?<=[\s;&|(]))\()"
    r"|(?P<close>\))",
    re.MULTILINE,
)
PATH_WRITE = re.compile(
    r"Path\(\s*(['\"])([^'\"]+)\1\s*\)[^\n]*?\.write_(?:text|bytes)\("
    r"|open\(\s*(['\"])([^'\"]+)\3\s*,\s*['\"][wax]"
)
OBJECT_WRITE = re.compile(r"\b\w+\.write_(?:text|bytes)\(")


def in_place_edit(command: str) -> str | None:
    for tool in ("sed", "perl"):
        if re.search(rf"(^|[\s;&|(]){tool}\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*i", command):
            return f"{tool} -i"
    return None


@dataclass
class ShellScan:
    """The first non-temporary shell write, and the cwd of the first Python invocation."""

    found: str | None = None
    python_seen: bool = False
    python_cwd: str | None = None


@dataclass
class Scopes:
    """Quoted literals and the saved shell state of each open subshell."""

    literals: list[str]
    saved: list[tuple[str | None, dict[str, str]]] = field(
        default_factory=list[tuple[str | None, dict[str, str]]]
    )

    def word(self, raw: str) -> str:
        return PLACEHOLDER.sub(lambda m: self.literals[int(m.group(1))], raw)

    def apply(self, event: re.Match[str], shell: Shell) -> bool:
        """Apply a state-changing event to `shell`; return False for any other event."""
        if event.group("open"):
            self.saved.append((shell.cwd, dict(shell.variables)))
        elif event.group("close"):
            if self.saved:
                shell.cwd, shell.variables = self.saved.pop()
        elif event.group("assign"):
            shell.variables[event.group("name")] = shell.expand(self.word(event.group("value")))
        elif event.group("cd"):
            target = event.group("dir")
            shell.cwd = shell.home if target is None else shell.absolute(self.word(target))
        elif event.group("mkdir"):
            shell.variables["_"] = shell.expand(self.word(event.group("made").split()[-1]))
        else:
            return False
        return True


def scan_shell(command: str, shell: Shell) -> ShellScan:
    scan = ShellScan()
    text, literals = shell_syntax(command)
    scopes = Scopes(literals)
    for event in EVENTS.finditer(text):
        if scopes.apply(event, shell):
            continue
        if event.group("python"):
            if not scan.python_seen:
                scan.python_seen, scan.python_cwd = True, shell.cwd
        else:
            raw = event.group("written") or event.group("teed")
            if raw.startswith(("&", "(")):
                continue
            target = scopes.word(raw)
            path = shell.absolute(target)
            if not temporary(path, shell.tmpdir):
                verb = "tee" if event.group("tee") else "redirect to"
                scan.found = f"{verb} {target}" + (f" ({path})" if path and path != target else "")
                return scan
    return scan


def python_write(code: str, resolver: Shell) -> str | None:
    for match in PATH_WRITE.finditer(code):
        literal = match.group(2) or match.group(4)
        if not temporary(resolver.absolute(literal), resolver.tmpdir):
            return f"Python write to {literal}"
    if (
        OBJECT_WRITE.search(code)
        and not PATH_WRITE.search(code)
        and not temporary(resolver.cwd, resolver.tmpdir)
        and not re.search(r"Path\(\s*['\"](/tmp/|/private/tmp/|/var/folders/)", code)
    ):
        return "Python write_text outside a temporary directory"
    return None


def violation(command: str, cwd: str | None, home: str, tmpdir: str) -> str | None:
    """Return a description of the first non-temporary write, or None."""
    edit = in_place_edit(command)
    if edit:
        return edit
    scan = scan_shell(command, Shell(cwd, home, tmpdir))
    if scan.found:
        return scan.found
    return python_write(inline_python(command), Shell(scan.python_cwd, home, tmpdir))


def command_of(event: dict[str, object]) -> str | None:
    tool = event.get("tool_name") or event.get("toolName")
    if tool not in SHELL_TOOLS:
        return None
    raw: object = event.get("tool_input") or event.get("toolArgs")
    if not isinstance(raw, dict):
        return None
    arguments = cast("dict[str, object]", raw)
    command = arguments.get("command", arguments.get("cmd"))
    if isinstance(command, list):
        return " ".join(str(part) for part in cast("list[object]", command))
    return command if isinstance(command, str) else None


def decide(event: dict[str, object], environ: dict[str, str]) -> dict[str, object] | None:
    command = command_of(event)
    if command is None:
        return None
    cwd = event.get("cwd")
    found = violation(
        command,
        cwd if isinstance(cwd, str) and cwd.startswith("/") else None,
        environ.get("HOME", "/nonexistent-home"),
        environ.get("TMPDIR", TEMP_ROOTS[0]),
    )
    if found is None:
        return None
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"{REMEDY} (matched: {found})",
        }
    }


def main() -> int:
    try:
        event = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        return 0
    if not isinstance(event, dict):
        return 0
    decision = decide(cast("dict[str, object]", event), dict(os.environ))
    if decision is not None:
        json.dump(decision, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
