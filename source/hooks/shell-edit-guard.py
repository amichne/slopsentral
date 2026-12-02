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
`mkdir`), subshells, quoted paths, every `tee` operand, and the working directory
the host supplies. Code run by `python -c`, `sh -c`, or an interpreter reading a
heredoc is checked against the shell state at that point. Command names count
only where a command starts, and substitutions run in their own scope, including
inside double quotes. Quoted strings and heredoc bodies are otherwise data. A path whose directory cannot be resolved is
treated as a repository path. An in-place stream edit (`sed -i`, `perl -i`) run
as a command is always denied.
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

    def fork(self) -> Shell:
        """A copy for a subshell, whose changes do not reach this shell."""
        return Shell(self.cwd, self.home, self.tmpdir, dict(self.variables))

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


HEREDOC = re.compile(r"(?<!<)<<-?\s*(?P<quote>['\"\\]?)(\w+)['\"]?")  # not a <<< here-string
COMMENT = re.compile(r"(?:^|(?<=[\s;&|(]))#[^\n]*", re.MULTILINE)  # after quotes are tokens
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")
PLACEHOLDER = re.compile("\x01(\\d+)\x02")  # a quoted string
BODY = re.compile("\x03(\\d+)\x04")  # a heredoc body
PATH_LIKE = re.compile(r"[\w./${}~@+:=-]+")
# Single quotes stop expansion: these stand-ins keep `'$S'` and `'~/x'` literal paths.
VERBATIM = str.maketrans({"$": "\x05", "~": "\x06", "`": "\x07"})
SHOWN = str.maketrans({"\x05": "$", "\x06": "~", "\x07": "`"})


@dataclass
class Syntax:
    """A command with heredoc bodies and quoted strings replaced by indexed tokens.

    Tokens keep data out of the event scan: `echo "a > b"` is not a redirect and
    `rg 'sed -i' docs` is not an in-place edit. A quoted single path-like word stays
    inline. Every other token can still be read back where the shell consumes it:
    as a redirect or `tee` target, or as the code an interpreter runs.
    """

    text: str
    literals: list[str]
    bodies: list[str]
    verbatim: set[int]  # literals that were single-quoted

    def word(self, raw: str) -> str:
        """A word as the shell reads it; single-quoted parts are not expanded."""

        def literal(match: re.Match[str]) -> str:
            index = int(match.group(1))
            text = self.literals[index]
            return text.translate(VERBATIM) if index in self.verbatim else text

        return PLACEHOLDER.sub(literal, raw)

    def code(self, arguments: str) -> str:
        """The code an interpreter runs from its arguments: `-c` strings and stdin heredocs."""
        parts = [self.literals[int(i)] for i in re.findall(r"-\w*c\s+\x01(\d+)\x02", arguments)]
        if "<<" in arguments:
            parts.extend(self.bodies[int(i)] for i in BODY.findall(arguments))
        return "\n".join(parts)


def lex(command: str) -> Syntax:
    lines, i = command.split("\n"), 0
    out: list[str] = []
    bodies: list[str] = []
    while i < len(lines):
        line = lines[i]
        i += 1
        marker = HEREDOC.search(line)
        if marker:
            body: list[str] = []
            while i < len(lines) and lines[i].strip() != marker.group(2):
                body.append(lines[i])
                i += 1
            i += 1
            text = "\n".join(body)
            # An unquoted delimiter expands the body, so its substitutions run.
            runs = (
                "" if marker.group("quote") else "".join(f" $({c}) " for c in substitutions(text))
            )
            line = line[: marker.start()] + f"<<\x03{len(bodies)}\x04{runs}" + line[marker.end() :]
            bodies.append(text)
        out.append(line)
    literals: list[str] = []
    verbatim: set[int] = set()

    def token(match: re.Match[str]) -> str:
        quoted = match.group(0)
        inner = quoted[1:-1]
        single = quoted.startswith("'")
        if PATH_LIKE.fullmatch(inner):
            return inner.translate(VERBATIM) if single else inner
        literals.append(inner if single else inner.replace('\\"', '"'))
        placeholder = f"\x01{len(literals) - 1}\x02"
        if single:
            verbatim.add(len(literals) - 1)
            return placeholder
        # A double-quoted string still runs its substitutions: scan each one in its own scope.
        return placeholder + "".join(f" $({QUOTED.sub(token, c)}) " for c in substitutions(inner))

    text = COMMENT.sub("", QUOTED.sub(token, "\n".join(out)))
    return Syntax(re.sub(r"`([^`]*)`", r"$(\1)", text), literals, bodies, verbatim)


def substitutions(text: str) -> list[str]:
    """The commands in each `$(...)` and backtick substitution of double-quoted text."""
    found: list[str] = []
    i = 0
    while i < len(text):
        if text.startswith("$(", i) and not text.startswith("$((", i):
            depth, j = 1, i + 2
            while j < len(text) and depth:
                depth += {"(": 1, ")": -1}.get(text[j], 0)
                j += 1
            found.append(text[i + 2 : j - 1])
            i = j
        elif text[i] == "`" and (end := text.find("`", i + 1)) > i:
            found.append(text[i + 1 : end])
            i = end + 1
        else:
            i += 2 if text[i] == "\\" else 1
    return found


# A command starts at the beginning of a line, after a separator or an opening
# `(`, `$(` or `{`, and again after each leading assignment or prefix word.
SEPARATOR = re.compile(r"(?:^|[;|\n(]|(?<![<>])&|(?<![$\w]){|\$\()[ \t]*", re.MULTILINE)
PREFIX = re.compile(
    r"(?:(?:export\s+)?[A-Za-z_]\w*=(?:\$\([^)]*\)|[^\s;&|)<>])*"
    r"|(?:then|do|else|elif|if|while|until|!)"
    r"|(?:time|command|exec|env|sudo|nohup|xargs)(?:\s+-\S+)*)[ \t]+"
)


def command_starts(text: str) -> set[int]:
    starts: set[int] = set()
    for separator in SEPARATOR.finditer(text):
        position = separator.end()
        while position not in starts:
            starts.add(position)
            prefix = PREFIX.match(text, position)
            if prefix:
                position = prefix.end()
    return starts


# Events named here count only where a command starts: `rg tee src` runs rg, not tee.
COMMAND_EVENTS = ("inplace", "assign", "cd", "mkdir", "tee", "interpreter")
COMMAND = r"(?:^|(?<=[\s;&|(]))"
WORD = r"[^\s;&|)<>]+"
EVENTS = re.compile(
    rf"(?P<inplace>{COMMAND}(?P<tool>sed|perl)\s+(?:-[a-zA-Z]*\s+)*(?:-[a-zA-Z]*i|--in-place))"
    rf"|(?P<assign>{COMMAND}(?:export\s+)?(?P<name>[A-Za-z_]\w*)="
    r"(?P<value>(?:\$\([^)]*\)|[^\s;&|)<>])*))"
    rf"|(?P<cd>{COMMAND}cd(?:\s+(?P<dir>{WORD}))?(?=\s|$|[;&|)]))"
    rf"|(?P<mkdir>{COMMAND}mkdir(?:\s+-\w+)*(?P<made>(?:\s+[^\s;&|)<>-][^\s;&|)<>]*)+))"
    rf"|(?P<redirect>(?<![<>=-])(?:\d|&)?>{{1,2}}\|?\s*(?P<written>{WORD}))"
    rf"|(?P<tee>{COMMAND}tee(?P<teed>(?:\s+{WORD})+))"
    rf"|(?P<interpreter>{COMMAND}(?P<language>python3?|bash|zsh|sh)\b)"
    # Subshells and command substitutions keep their cd and assignments to themselves.
    rf"|(?P<open>\$\(|{COMMAND}\()"
    r"|(?P<close>\))",
    re.MULTILINE,
)
ARGUMENTS = re.compile(r"[^;&|\n)]*")
PATH_WRITE = re.compile(
    r"Path\(\s*(['\"])([^'\"]+)\1\s*\)[^\n]*?\.write_(?:text|bytes)\("
    r"|open\(\s*(['\"])([^'\"]+)\3\s*,\s*['\"][wax]"
)
OBJECT_WRITE = re.compile(r"\b\w+\.write_(?:text|bytes)\(")


@dataclass
class Scopes:
    """The saved shell state of each open subshell or command substitution."""

    syntax: Syntax
    saved: list[tuple[str | None, dict[str, str]]] = field(
        default_factory=list[tuple[str | None, dict[str, str]]]
    )

    def word(self, raw: str) -> str:
        return self.syntax.word(raw)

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


def written(verb: str, target: str, shell: Shell) -> str | None:
    """Describe a write to `target` outside temporary directories, or return None."""
    path = shell.absolute(target)
    if temporary(path, shell.tmpdir):
        return None
    found = f"{verb} {target}" + (f" ({path})" if path and path != target else "")
    return found.translate(SHOWN)


def interpreted(event: re.Match[str], syntax: Syntax, shell: Shell) -> str | None:
    """Check the code an interpreter runs here, against the shell state at this point."""
    arguments = ARGUMENTS.match(syntax.text, event.end())
    code = syntax.code(arguments.group(0) if arguments else "")
    if not code:
        return None
    if event.group("language").startswith("python"):
        return python_write(code, shell)
    return scan(code, shell.fork())


def write_event(event: re.Match[str], syntax: Syntax, shell: Shell) -> str | None:
    """Check an event that may write a file: an in-place edit, interpreter, tee, or redirect."""
    if event.group("inplace"):
        return f"{event.group('tool')} -i"
    if event.group("interpreter"):
        return interpreted(event, syntax, shell)
    if event.group("tee"):
        operands = [w for w in event.group("teed").split() if not w.startswith("-")]
        return next((f for w in operands if (f := written("tee", syntax.word(w), shell))), None)
    if event.group("written").startswith(("&", "(")):
        return None
    return written("redirect to", syntax.word(event.group("written")), shell)


def scan(command: str, shell: Shell) -> str | None:
    """Return a description of the first non-temporary write, or None."""
    syntax = lex(command)
    scopes = Scopes(syntax)
    starts = command_starts(syntax.text)
    position = 0
    while event := EVENTS.search(syntax.text, position):
        position = event.end()
        if event.start() not in starts and any(event.group(k) for k in COMMAND_EVENTS):
            # An argument, not a command: rescan its words for redirects and substitutions.
            position = event.start() + 1
            continue
        if event.group("assign"):
            # `x=$(cmd)` runs cmd in its own scope before x is set.
            value = syntax.word(event.group("value"))
            for code in substitutions(value):
                if found := scan(code, shell.fork()):
                    return found
        if not scopes.apply(event, shell) and (found := write_event(event, syntax, shell)):
            return found
    return None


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
    return scan(command, Shell(cwd, home, tmpdir))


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
