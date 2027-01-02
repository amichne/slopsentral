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
"""Prove how a Python program reacts to each failure of each effect that it has.

A case gives a program its files and arguments in a synthetic user's world. The sweep records each
file, process and network effect of one normal run. Then it runs the program again for each effect
site and each way in which that effect can fail, and once in each unusual user profile. Nobody has to
think of the edge cases, because they come from what the program does.

Each run must end in a declared outcome. A failure must not look like success, a protected file must
be whole, and no staged file may stay. An effect in the source that no case reaches is a finding too.

This does NOT prove an effect of a child process that is not Python, a failure of `stat`, `fsync` or
a write to an open file, or two failures in one run.
"""

import argparse
import ast
import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Final, TypeGuard

import fault_sandbox
from fault_network import Break, Broken, CertificateError, Network, certificate, hosts

HERE = Path(__file__).resolve().parent
TIME_LIMIT = 60
STOP_LIMIT = 5
KILLED_EXIT = -9


class Kind(StrEnum):
    READ = "READ"
    LIST = "LIST"
    WRITE = "WRITE"
    MAKE = "MAKE"
    RENAME = "RENAME"
    REMOVE = "REMOVE"
    MODE = "MODE"
    START = "START"
    CONNECT = "CONNECT"


class Fault(StrEnum):
    NONE = ""
    GONE = "GONE"
    DENIED = "DENIED"
    UNREADABLE = "UNREADABLE"
    NO_SPACE = "NO_SPACE"
    CROSS_DEVICE = "CROSS_DEVICE"
    REFUSED = "REFUSED"
    TIMED_OUT = "TIMED_OUT"
    UNRESOLVED = "UNRESOLVED"
    FAILED = "FAILED"
    DIED = "DIED"
    KILLED = "KILLED"


FAULTS: Mapping[Kind, tuple[Fault, ...]] = {
    Kind.READ: (Fault.GONE, Fault.DENIED, Fault.UNREADABLE),
    Kind.LIST: (Fault.GONE, Fault.DENIED),
    Kind.WRITE: (Fault.DENIED, Fault.NO_SPACE, Fault.KILLED),
    Kind.MAKE: (Fault.DENIED, Fault.NO_SPACE, Fault.KILLED),
    Kind.RENAME: (Fault.DENIED, Fault.CROSS_DEVICE, Fault.KILLED),
    Kind.REMOVE: (Fault.DENIED, Fault.KILLED),
    Kind.MODE: (Fault.DENIED, Fault.KILLED),
    Kind.START: (Fault.GONE, Fault.DENIED),
    Kind.CONNECT: (Fault.REFUSED, Fault.TIMED_OUT, Fault.UNRESOLVED),
}
CHILD_FAULTS = (Fault.FAILED, Fault.DIED)


class Profile(StrEnum):
    """A user whose machine differs from the author's. `SAME` profiles must not change the result."""

    PLAIN = "PLAIN"
    GIT_CONFIG = "GIT_CONFIG"
    GIT_HOOK = "GIT_HOOK"
    NO_HOME = "NO_HOME"
    ASCII = "ASCII"
    NOISY = "NOISY"
    AWKWARD_PATH = "AWKWARD_PATH"
    RAW_NAMES = "RAW_NAMES"
    FULL_DISK = "FULL_DISK"


RAW_NAME: Final = os.fsdecode(b"caf\xe9 \n.txt")
SAME = frozenset(Profile) - {Profile.RAW_NAMES, Profile.FULL_DISK}

# Each setting is one that a person can have, and that changes what Git prints or does.
GIT_CONFIG = """\
[color]
\tui = always
[core]
\tquotePath = true
\tpager = false
\tabbrev = 4
\tautocrlf = input
[diff]
\tnoprefix = true
\tmnemonicPrefix = true
\texternal = false
\trenames = copies
\tcontext = 0
\tsubmodule = log
[status]
\tshort = true
\tbranch = true
\trelativePaths = true
\tshowUntrackedFiles = no
[log]
\tdecorate = full
\tshowSignature = true
\tdate = relative
[init]
\tdefaultBranch = unusual
[commit]
\tgpgSign = true
[tag]
\tsort = -refname
[column]
\tui = always
"""
NOISE = {
    "CLICOLOR_FORCE": "1",
    "COLUMNS": "20",
    "FORCE_COLOR": "1",
    "GIT_PAGER": "false",
    "PAGER": "false",
    "PYTHONWARNINGS": "default",
    "TZ": "Pacific/Kiritimati",
    "UV_NATIVE_TLS": "true",
}


class Rule(StrEnum):
    CRASHED = "CRASHED"
    """The program ended with a traceback."""
    UNDECLARED_EXIT = "UNDECLARED_EXIT"
    BAD_OUTPUT = "BAD_OUTPUT"
    """The output is not the declared JSON."""
    HIDDEN = "HIDDEN"
    """An effect failed, and the program reported success with another result."""
    TORN = "TORN"
    """A protected file held neither its old nor its new content."""
    LEFT_BEHIND = "LEFT_BEHIND"
    """After a failure, a temporary or staged file remained."""
    PARTIAL = "PARTIAL"
    """After a failure, the files were in neither the old nor the complete new state."""
    NOT_INJECTED = "NOT_INJECTED"
    """The failure did not occur, so the run proves nothing."""
    HUNG = "HUNG"
    CHANGED = "CHANGED"
    """A user profile changed the result."""
    FOREIGN_WRITE = "FOREIGN_WRITE"
    """The program tried to change a file, or a repository, that the caller did not name."""
    UNREACHED = "UNREACHED"
    """No case reaches this effect, so its failures are unknown."""
    STALE_REASON = "STALE_REASON"
    """The case file excuses an effect that needs no excuse."""
    UNSTABLE = "UNSTABLE"
    """Two normal runs differ, so no run can be judged."""
    BAD_CONTROL = "BAD_CONTROL"
    """The normal run did not give the declared exit status."""


class Output(StrEnum):
    """What the standard output of each run holds."""

    TEXT = "TEXT"
    JSON = "JSON"
    JSON_OR_EMPTY = "JSON_OR_EMPTY"
    """One JSON value, or nothing when the program has nothing to report or uses the error stream."""


class Containment(StrEnum):
    """What keeps a program from the real files."""

    KERNEL = "KERNEL"
    """The kernel refuses a change outside the world, also in a child process."""
    PYTHON = "PYTHON"
    """Only the audit hook refuses it, so a child process that is not Python has no limit."""


class CaseError(Exception):
    """A case file that cannot be used."""


@dataclass(frozen=True, slots=True)
class Case:
    name: str
    files: Mapping[str, str]
    setup: tuple[tuple[str, ...], ...]
    arguments: tuple[str, ...]
    stdin: str
    environment: Mapping[str, str]
    exit: int
    protect: tuple[str, ...]
    answers: Mapping[str, str]
    """The content that the network has for each URL."""


@dataclass(frozen=True, slots=True)
class Subject:
    """One program, its outcomes, and the cases that reach its effects."""

    program: str
    installs: Mapping[str, str]
    """Files to copy into the world, for a program that uses the files around it."""
    modules: tuple[str, ...]
    tools: tuple[str, ...]
    failures: frozenset[int]
    refusal: str
    """A pattern for a failure that the program reports in its output with a success status."""
    output: Output
    unreached: Mapping[str, str]
    degrades: Mapping[str, str]
    """Failures that may change a result: a function, or `function:FAULT`, with the reason."""
    partial: str
    """Why a failure may leave a part of the result, or an empty text when it may not."""
    volatile: tuple[str, ...]
    """Patterns for values that differ between two equal runs, such as a duration."""
    cases: tuple[Case, ...]


@dataclass(frozen=True, slots=True)
class Finding:
    rule: Rule
    case: str
    run: str
    detail: str


@dataclass(frozen=True, slots=True)
class Report:
    program: str
    sites: int
    runs: int
    containment: Containment
    skipped: tuple[Profile, ...]
    """The profiles that this file system cannot have."""
    findings: tuple[Finding, ...]


@dataclass(frozen=True, slots=True)
class Plan:
    profile: Profile = Profile.PLAIN
    kind: str = ""
    site: str = ""
    function: str = ""
    fault: Fault = Fault.NONE
    nth: int = 0
    denied: str = ""
    """A path that the user may not read at any time."""
    answer: Broken | None = None

    def label(self) -> str:
        if self.answer is not None:
            return f"{self.answer.how} answer {self.answer.nth} of {self.answer.url}"
        if self.fault is Fault.NONE:
            return f"profile {self.profile}"
        return f"{self.fault} at {self.kind} {self.nth} in {self.function} ({self.site})"


type Tree = Mapping[str, str]


@dataclass(frozen=True, slots=True)
class Run:
    status: int
    hung: bool
    stdout: str
    stderr: str
    json: bool
    after: Tree
    leftovers: tuple[str, ...]
    foreign: bool
    effects: tuple[Mapping[str, str], ...]
    requests: tuple[str, ...]
    hit: bool
    """Whether the planned failure occurred."""


@dataclass
class World:
    """The files of one synthetic user. `base` also holds what the program must not see."""

    base: Path
    profile: Profile
    volatile: tuple[str, ...] = ()
    work: Path = field(init=False)
    home: Path = field(init=False)

    def __post_init__(self) -> None:
        name = "it's $HOME & co" if self.profile is Profile.AWKWARD_PATH else "user"
        self.home = self.base / name
        self.work = self.home / "work"

    def environment(self, extra: Mapping[str, str]) -> dict[str, str]:
        """Only these variables exist. Nothing of the real user's environment reaches the program."""
        values = {
            "HOME": str(self.home),
            "PATH": f"{self.base / 'control/bin'}{os.pathsep}{os.environ['PATH']}",
            "TMPDIR": str(self.base / "tmp"),
            "LC_ALL": "C.UTF-8",
            "PYTHONPATH": str(self.base / "control/probe"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "FAULT_PLAN": str(self.base / "control/plan.json"),
            "TOOL_RULES": str(self.base / "control/rules.json"),
            "GIT_CONFIG_NOSYSTEM": "1",
            # A background process of Git would change the world after the program ends.
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "maintenance.auto",
            "GIT_CONFIG_VALUE_0": "false",
            **extra,
        }
        match self.profile:
            case Profile.ASCII:
                values |= {"LC_ALL": "C", "PYTHONCOERCECLOCALE": "0", "PYTHONUTF8": "0"}
            case Profile.NOISY:
                values |= NOISE
            case Profile.NO_HOME:
                del values["HOME"]
            case Profile.GIT_HOOK:
                git = self.repository() / ".git"
                values |= {"GIT_DIR": str(git), "GIT_INDEX_FILE": str(git / "index")}
            case (
                Profile.PLAIN
                | Profile.GIT_CONFIG
                | Profile.AWKWARD_PATH
                | Profile.RAW_NAMES
                | Profile.FULL_DISK
            ):
                pass
        return values

    def repository(self) -> Path:
        """The repository whose hook started the program."""
        return self.base / "foreign"

    def fill(self, value: str, root: Path) -> str:
        return value.replace("{world}", str(self.work)).replace("{root}", str(root))

    def neutral(self, value: str) -> str:
        """The value without what may differ between two equal runs."""
        plain = value.replace(str(self.base), "{base}").replace("it's $HOME & co", "user")
        for pattern in self.volatile:
            plain = re.sub(pattern, "{volatile}", plain)
        return plain


def is_mapping(value: object) -> TypeGuard[Mapping[str, object]]:
    return isinstance(value, dict)


def is_array(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def texts(value: object) -> tuple[str, ...]:
    if not is_array(value):
        message = f"expected an array of strings, found {value!r}"
        raise CaseError(message)
    found = tuple(item for item in value if isinstance(item, str))
    if len(found) != len(value):
        message = f"expected only strings in {value!r}"
        raise CaseError(message)
    return found


def table(value: object) -> dict[str, str]:
    if not is_mapping(value):
        message = f"expected an object of strings, found {value!r}"
        raise CaseError(message)
    return dict(zip(value, texts(list(value.values())), strict=True))


def string(value: object) -> str:
    if not isinstance(value, str):
        message = f"expected a string, found {value!r}"
        raise CaseError(message)
    return value


def number(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        message = f"expected an integer, found {value!r}"
        raise CaseError(message)
    return value


def fields(value: object, required: set[str], optional: set[str]) -> Mapping[str, object]:
    if not is_mapping(value) or not required <= set(value) <= required | optional:
        message = f"expected an object with {sorted(required)}, optional {sorted(optional)}"
        raise CaseError(message)
    return value


def parse_case(value: object) -> Case:
    optional = {"files", "setup", "arguments", "stdin", "environment", "exit", "protect", "answers"}
    given = fields(value, {"name"}, optional)
    setup = given.get("setup", [])
    if not is_array(setup):
        message = "setup must be an array of commands"
        raise CaseError(message)
    return Case(
        name=string(given["name"]),
        files=table(given.get("files", {})),
        setup=tuple(texts(command) for command in setup),
        arguments=texts(given.get("arguments", [])),
        stdin=string(given.get("stdin", "")),
        environment=table(given.get("environment", {})),
        exit=number(given.get("exit", 0)),
        protect=texts(given.get("protect", [])),
        answers=table(given.get("answers", {})),
    )


def parse_subject(value: object) -> Subject:
    optional = {"modules", "tools", "failures", "refusal", "output", "unreached", "degrades"}
    optional |= {"partial", "volatile", "installs"}
    given = fields(value, {"program", "cases"}, optional)
    cases, failures = given["cases"], given.get("failures", [])
    if not is_array(cases) or not cases or not is_array(failures):
        message = "cases must be an array with a case, and failures an array"
        raise CaseError(message)
    output = string(given.get("output", "TEXT"))
    if output not in set(Output):
        message = f"output must be one of {', '.join(Output)}, found {output}"
        raise CaseError(message)
    return Subject(
        program=string(given["program"]),
        installs=table(given.get("installs", {})),
        modules=texts(given.get("modules", [])),
        tools=texts(given.get("tools", [])),
        failures=frozenset(number(status) for status in failures),
        refusal=string(given.get("refusal", "")),
        output=Output(output),
        unreached=table(given.get("unreached", {})),
        degrades=table(given.get("degrades", {})),
        partial=string(given.get("partial", "")),
        volatile=texts(given.get("volatile", [])),
        cases=tuple(parse_case(case) for case in cases),
    )


def read_subject(path: Path) -> Subject:
    try:
        return parse_subject(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, CaseError) as error:
        message = f"{path}: {error}"
        raise CaseError(message) from error


# Effects in the source

# Methods of a path or of a module that the file does not import by name.
ANY_OBJECT = frozenset(
    {
        "open",
        "read_text",
        "read_bytes",
        "write_text",
        "write_bytes",
        "touch",
        "iterdir",
        "glob",
        "rglob",
        "walk",
        "mkdir",
        "symlink_to",
        "hardlink_to",
        "unlink",
        "rmdir",
        "chmod",
        "urlopen",
        "create_connection",
    }
)
BY_MODULE = {
    "os": (
        "open",
        "truncate",
        "listdir",
        "scandir",
        "walk",
        "fwalk",
        "mkdir",
        "makedirs",
        "link",
        "symlink",
        "replace",
        "rename",
        "renames",
        "remove",
        "unlink",
        "rmdir",
        "removedirs",
        "chmod",
        "chown",
        "utime",
        "system",
        "popen",
        "posix_spawn",
        "posix_spawnp",
        "execl",
        "execle",
        "execlp",
        "execlpe",
        "execv",
        "execve",
        "execvp",
        "execvpe",
    ),
    "shutil": (
        "rmtree",
        "copytree",
        "copyfile",
        "copy",
        "copy2",
        "copymode",
        "copystat",
        "move",
        "chown",
        "make_archive",
        "unpack_archive",
    ),
    "subprocess": (
        "run",
        "Popen",
        "call",
        "check_call",
        "check_output",
        "getoutput",
        "getstatusoutput",
    ),
    "tempfile": (
        "mkdtemp",
        "mkstemp",
        "TemporaryDirectory",
        "TemporaryFile",
        "NamedTemporaryFile",
    ),
    "glob": ("glob", "iglob"),
    **dict.fromkeys(("io", "gzip", "bz2", "lzma", "codecs"), ("open",)),
    "urllib.request": ("urlopen", "urlretrieve"),
    "socket": ("create_connection", "getaddrinfo"),
}
NAMED = frozenset(f"{module}.{name}" for module, names in BY_MODULE.items() for name in names)
LAZY = frozenset({"iterdir", "glob", "iglob", "rglob", "scandir", "walk", "fwalk"})


@dataclass(frozen=True, slots=True)
class Written:
    """One effect that the source names."""

    module: str
    function: str
    lines: range
    call: str
    lazy: bool
    """The effect happens where the function uses the result, and not where it makes the call."""


@dataclass(frozen=True, slots=True)
class Imports:
    """What the names of one source file mean."""

    modules: Mapping[str, str]
    members: Mapping[str, str]
    values: frozenset[str]
    """The names that the file also gives to a value, so `site.read_text()` can be a read."""
    functions: frozenset[str]
    """The functions that the file defines. `self.open` is one of them, or an effect of a base."""

    def dotted(self, node: ast.expr) -> str | None:
        """The full name of an imported module or member, or `None` for another value."""
        match node:
            case ast.Name(name):
                return self.members.get(name, self.modules.get(name))
            case ast.Attribute(base, name) if (known := self.dotted(base)) is not None:
                return f"{known}.{name}"
            case _:
                return None

    def is_module(self, node: ast.expr) -> bool:
        return isinstance(node, ast.Name) and node.id in self.modules and node.id not in self.values


def imports(tree: ast.AST) -> Imports:
    modules: dict[str, str] = {}
    members: dict[str, str] = {}
    functions: set[str] = set()
    values: set[str] = set()
    for node in ast.walk(tree):
        match node:
            case ast.Import(names):
                for name in names:
                    top = name.name if name.asname else name.name.partition(".")[0]
                    modules[name.asname or top] = top
            case ast.ImportFrom(str(module), names):
                members |= {name.asname or name.name: f"{module}.{name.name}" for name in names}
            case ast.FunctionDef(function) | ast.AsyncFunctionDef(function):
                functions.add(function)
            case ast.Name(value, ast.Store()) | ast.arg(value):
                values.add(value)
            case _:
                pass
    return Imports(modules, members, frozenset(values), frozenset(functions))


def effect_name(call: ast.Call, known: Imports) -> str | None:
    """The name of the effect that a call can have, or `None`."""
    full = known.dotted(call.func)
    if full in NAMED:
        return full
    match call.func:
        # With `closefd` the file is a descriptor that is already open.
        case ast.Name("open") if full is None and all(
            keyword.arg != "closefd" for keyword in call.keywords
        ):
            return "open"
        # The other functions of a module, such as `ast.walk`, have no effect of their own.
        case ast.Attribute(base, _) if known.is_module(base):
            return None
        case ast.Attribute(ast.Name("self" | "cls"), name) if name in known.functions:
            return None
        # `str.replace` takes two values; `Path.replace` and `Path.rename` take one.
        case ast.Attribute(_, name) if name in ANY_OBJECT or (
            name in {"replace", "rename"} and len(call.args) == 1
        ):
            return f".{name}"
        case _:
            return None


def own_lines(node: ast.stmt) -> range:
    """The lines of a statement without the statements inside it."""
    inner = [child.lineno for child in ast.iter_child_nodes(node) if isinstance(child, ast.stmt)]
    last = min(inner) if inner else (node.end_lineno or node.lineno) + 1
    return range(node.lineno, max(last, node.lineno + 1))


def written_effects(path: Path, module: str) -> Iterator[Written]:
    """Find the effects in one source file, except in the tests that it carries."""

    def walk(node: ast.AST, scope: tuple[str, ...], lines: range) -> Iterator[Written]:
        for child in ast.iter_child_nodes(node):
            inside = own_lines(child) if isinstance(child, ast.stmt) else lines
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                if not child.name.startswith("test_"):
                    yield from walk(child, (*scope, child.name), inside)
                continue
            if isinstance(child, ast.Call) and (name := effect_name(child, known)) is not None:
                lazy = name.rpartition(".")[2] in LAZY
                yield Written(module, ".".join(scope), inside, name, lazy)
            yield from walk(child, scope, inside)

    parsed = ast.parse(path.read_bytes())
    known = imports(parsed)
    return walk(parsed, (), range(0))


# One run


def content(path: Path, world: World) -> str:
    mode = path.lstat().st_mode
    if stat.S_ISLNK(mode):
        return world.neutral(f"link {path.readlink()}")
    if stat.S_ISDIR(mode):
        return "directory"
    if not stat.S_ISREG(mode):
        return f"special file {stat.S_IFMT(mode):o}"  # a read of a pipe can wait forever
    plain = world.neutral(path.read_bytes().decode(errors="surrogateescape"))
    digest = hashlib.sha256(plain.encode(errors="surrogateescape")).hexdigest()
    return f"{mode & 0o777:o} {digest}"


def tree(top: Path, world: World) -> dict[str, str]:
    """Each path and its content. Git's index is left out, because it holds file times."""
    found: dict[str, str] = {}
    for folder, directories, files in os.walk(top):
        for name in (*directories, *files):
            path = Path(folder, name)
            relative = path.relative_to(top).as_posix()
            if not relative.endswith(".git/index"):
                found[world.neutral(relative)] = content(path, world)
    return found


def state(world: World) -> dict[str, str]:
    """The files that the program can change: its directory, and the rest of the home directory."""
    others = {
        f"~/{name}": value
        for name, value in tree(world.home, world).items()
        if name.split("/")[0] not in {"work", ".gitconfig"}
    }
    return tree(world.work, world) | others


def prepare(subject: Subject, case: Case, world: World, root: Path) -> None:
    """Build the world of a case. Each command of the setup must succeed."""
    for folder in ("control/bin", "control/probe", "tmp"):
        (world.base / folder).mkdir(parents=True)
    world.work.mkdir(parents=True)
    _ = shutil.copy2(HERE / "fault_probe.py", world.base / "control/probe/sitecustomize.py")
    source = (HERE / "fault_tool.py").read_text(encoding="utf-8")
    for tool in subject.tools:
        stand_in = world.base / "control/bin" / tool
        _ = stand_in.write_text(f"#!{sys.executable} -IS\n{source}", encoding="utf-8")
        stand_in.chmod(0o755)
    for name, content in case.files.items():
        path = world.work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(content, encoding="utf-8")
    for name, source_path in subject.installs.items():
        path = world.work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if (root / source_path).is_dir():
            _ = shutil.copytree(root / source_path, path)
        else:
            _ = shutil.copy2(root / source_path, path)
    run_setup(case, world, root)
    if world.profile is Profile.GIT_CONFIG:
        _ = (world.home / ".gitconfig").write_text(GIT_CONFIG, encoding="utf-8")
    if world.profile is Profile.RAW_NAMES:
        _ = (world.work / RAW_NAME).write_bytes(b"caf\xe9\n")


def run_setup(case: Case, world: World, root: Path) -> None:
    plain = World(world.base, Profile.PLAIN).environment({})
    if world.profile is Profile.AWKWARD_PATH:
        plain["HOME"] = str(world.home)
    identity = {
        f"GIT_{role}_{name}": value
        for role in ("AUTHOR", "COMMITTER")
        for name, value in (
            ("NAME", "Synthetic"),
            ("EMAIL", "user@example.invalid"),
            ("DATE", "2026-01-01T00:00:00Z"),
        )
    }
    commands = [[world.fill(word, root) for word in command] for command in case.setup]
    if world.profile is Profile.GIT_HOOK:
        commands.append(["git", "init", "-q", str(world.repository())])
    for command in commands:
        result = subprocess.run(
            command,
            cwd=world.work,
            env=plain | identity,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode:
            message = f"{case.name}: setup {command} failed: {result.stderr.strip()}"
            raise CaseError(message)


@dataclass(frozen=True, slots=True)
class Ended:
    status: int
    hung: bool
    stdout: bytes
    stderr: bytes


def contained(program: list[str], world: World, environment: dict[str, str], stdin: bytes) -> Ended:
    """Run the program in its world, and stop what it started. `fault_sandbox.py` has the limits."""
    sandbox = [sys.executable, "-IS", str(HERE / "fault_sandbox.py"), str(world.base)]
    with subprocess.Popen(
        [*sandbox, sys.executable, *program],
        cwd=world.work,
        env=environment,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as process:
        try:
            stdout, stderr = process.communicate(stdin, timeout=TIME_LIMIT)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                stdout, stderr = process.communicate(timeout=STOP_LIMIT)
            except subprocess.TimeoutExpired as error:  # a process that nothing stopped has a pipe
                process.kill()
                stdout, stderr = error.stdout or b"", error.stderr or b""
            return Ended(0, hung=True, stdout=stdout, stderr=stderr)
        return Ended(process.returncode, hung=False, stdout=stdout, stderr=stderr)


def observe(subject: Subject, case: Case, plan: Plan, root: Path) -> Run:
    with tempfile.TemporaryDirectory(prefix="fault-sweep-") as directory:
        base = Path(directory).resolve()
        world = World(base, plan.profile, subject.volatile)
        prepare(subject, case, world, root)
        installed = [name for name, file in subject.installs.items() if file == subject.program]
        program = (world.work / installed[0] if installed else root / subject.program).resolve()
        log = base / "control/log"
        _ = (base / "control/plan.json").write_text(
            json.dumps(
                {
                    "program": str(program),
                    "scope": f"{program.parent}{os.sep}",
                    "world": str(base),
                    "log": str(log),
                    "rules": str(base / "control/rules.json"),
                    "kind": plan.kind,
                    "site": plan.site,
                    "fault": plan.fault.value,
                    "nth": plan.nth,
                    "denied": plan.denied,
                    "largest_file": 0 if plan.profile is Profile.FULL_DISK else -1,
                }
            ),
            encoding="utf-8",
        )
        foreign = tree(world.repository(), world)
        extra = {name: world.fill(value, root) for name, value in case.environment.items()}
        arguments = [world.fill(argument, root) for argument in case.arguments]
        requests: tuple[str, ...] = ()
        # A pipe takes the output, because a limit on file size must not change what it shows.
        with network(case, plan, base) as simulated:
            if simulated is not None:
                extra = simulated.environment() | extra
            ended = contained(
                [str(program), *arguments],
                world,
                world.environment(extra),
                world.fill(case.stdin, root).encode(),
            )
            if simulated is not None:
                requests = tuple(simulated.requests)
        lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        effects = tuple(table(json.loads(line)) for line in lines)
        broken = plan.answer
        return Run(
            status=ended.status,
            hung=ended.hung,
            stdout=world.neutral(ended.stdout.decode(errors="backslashreplace")),
            stderr=world.neutral(ended.stderr.decode(errors="backslashreplace")),
            json=is_json(ended.stdout),
            after=state(world),
            leftovers=tuple(tree(base / "tmp", world)),
            foreign=tree(world.repository(), world) != foreign,
            effects=effects,
            requests=requests,
            hit=requests.count(broken.url) >= broken.nth
            if broken is not None
            else any(effect["detail"] == "HIT" for effect in effects)
            and (plan.fault not in CHILD_FAULTS or used(base / "control/rules.json")),
        )


def used(rules: Path) -> bool:
    """Whether the stand-in took its rule. A cleaned environment can hide the rule from it."""
    return json.loads(rules.read_text(encoding="utf-8")) == []


def network(case: Case, plan: Plan, base: Path) -> Network | contextlib.nullcontext[None]:
    if not case.answers:
        return contextlib.nullcontext()
    answers = {url: content.encode() for url, content in case.answers.items()}
    return Network(answers, certificate(base / "control", hosts(answers)), plan.answer)


# Judgement


def is_json(stdout: bytes) -> bool:
    """A report on the standard output is one JSON value. Other streams are for a person."""
    try:
        _ = json.loads(stdout)
    except ValueError:
        return False
    return True


def excerpt(run: Run) -> str:
    shown = (run.stderr.strip() or run.stdout.strip()).splitlines()
    return f"exit {run.status}: {shown[-1][:300] if shown else 'no output'}"


def judge_outcome(subject: Subject, case: Case, run: Run) -> Iterator[tuple[Rule, str]]:
    """The rules for each run that was not killed."""
    silent = subject.output is Output.JSON_OR_EMPTY and run.stdout == ""
    if run.hung:
        yield Rule.HUNG, f"more than {TIME_LIMIT} seconds"
    elif "Traceback (most recent call last)" in run.stderr:
        yield Rule.CRASHED, excerpt(run)
    elif run.status not in subject.failures | {case.exit}:
        yield Rule.UNDECLARED_EXIT, excerpt(run)
    elif not (run.json or subject.output is Output.TEXT or silent):
        yield Rule.BAD_OUTPUT, excerpt(run)
    if run.foreign:
        yield Rule.FOREIGN_WRITE, "the repository in GIT_DIR changed"
    for effect in run.effects:
        if effect["detail"] == "OUTSIDE":
            yield Rule.FOREIGN_WRITE, f"{effect['function']} ({effect['site']})"


@dataclass(frozen=True, slots=True)
class Trial:
    """A case with what its normal run did, which each other run is compared with."""

    subject: Subject
    case: Case
    control: Run
    before: Tree

    def refused(self, run: Run) -> bool:
        """Whether the program reported a failure."""
        pattern = self.subject.refusal
        return (
            run.status != self.case.exit
            or (pattern != "" and re.search(pattern, run.stdout) is not None)
            # A case can expect a refusal. Another message is then another refusal, except when the
            # output changed too: a wrong verdict with a warning is still a wrong verdict.
            or (
                run.status in self.subject.failures
                and run.stderr != self.control.stderr
                and run.stdout in {"", self.control.stdout}
            )
        )

    def same(self, run: Run) -> bool:
        """Whether the run gave the result of the normal run."""
        control = self.control
        on_stderr = control.status not in {0, *self.subject.failures} and control.stdout == ""
        return same_result(run, control) and (not on_stderr or run.stderr == control.stderr)

    def torn(self, run: Run) -> Iterator[tuple[Rule, str]]:
        for name in self.case.protect:
            if run.after.get(name) not in {self.before.get(name), self.control.after.get(name)}:
                yield Rule.TORN, name


def same_result(run: Run, control: Run) -> bool:
    return (run.status, run.stdout, run.after) == (control.status, control.stdout, control.after)


def files(found: Tree) -> Tree:
    """The tree without its directories, because an empty one misleads nobody."""
    return {name: value for name, value in found.items() if value != "directory"}


def judge_fault(trial: Trial, plan: Plan, run: Run) -> Iterator[tuple[Rule, str]]:
    if not run.hit:
        yield Rule.NOT_INJECTED, excerpt(run)
    if plan.fault is Fault.KILLED:
        yield from trial.torn(run)
        return
    yield from judge_outcome(trial.subject, trial.case, run)
    if not run.hung:
        yield from judge_state(trial, plan, run)


def judge_state(trial: Trial, plan: Plan, run: Run) -> Iterator[tuple[Rule, str]]:
    """Compare the files and the result after a failure. A case file can excuse these rules."""
    control, before = trial.control, trial.before
    yield from trial.torn(run)
    if not trial.refused(run) and not trial.same(run):
        yield Rule.HIDDEN, excerpt(run)
        return
    # A program that recovered must also remove its staged files. A cleanup that fails can leave its file.
    if plan.kind == Kind.REMOVE:
        return
    extra = sorted(set(run.after) - set(control.after) - set(before))
    extra += sorted(set(run.leftovers) - set(control.leftovers))
    complete = files(run.after) in (files(before), files(control.after))
    if extra:
        yield Rule.LEFT_BEHIND, ", ".join(extra[:5])
    elif trial.subject.partial == "" and not complete:
        yield Rule.PARTIAL, ", ".join(sorted(set(run.after) - set(before))[:5])


def judge_profile(trial: Trial, plan: Plan, run: Run) -> Iterator[tuple[Rule, str]]:
    yield from judge_outcome(trial.subject, trial.case, run)
    if plan.profile is Profile.FULL_DISK:
        yield from judge_state(trial, plan, run)
    elif plan.profile in SAME and not trial.same(run):
        after, expected = run.after, trial.control.after
        changed = sorted(
            name for name in set(after) | set(expected) if after.get(name) != expected.get(name)
        )
        yield Rule.CHANGED, f"{excerpt(run)}; files {changed[:5]}"


def function_of(effect: Mapping[str, str]) -> str:
    """The name of the function as the source has it, without a comprehension inside it."""
    return effect["function"].replace(".<locals>", "").split(".<")[0]


def site_plans(subject: Subject, effects: Sequence[Mapping[str, str]]) -> Iterator[Plan]:
    """Each fault of one site, at the first and at the last of its effects."""
    last = effects[-1]
    kind = Kind(last["kind"])
    faults = FAULTS[kind]
    if kind is Kind.START and Path(last["detail"]).name in subject.tools:
        faults = (*faults, *CHILD_FAULTS)
    for fault in faults:
        lasting = fault is Fault.DENIED and kind in {Kind.READ, Kind.LIST}
        for nth in sorted({1, len(effects)}):
            yield Plan(
                kind=kind,
                site=last["site"],
                function=function_of(last),
                fault=fault,
                nth=nth,
                denied=effects[nth - 1]["path"] if lasting else "",
            )


def plans(subject: Subject, control: Run, profiles: frozenset[Profile]) -> Iterator[Plan]:
    """Each fault of each effect site, each broken answer, and each user."""
    sites: defaultdict[tuple[str, str], list[Mapping[str, str]]] = defaultdict(list)
    for effect in control.effects:
        sites[effect["kind"], effect["site"]].append(effect)
    for effects in sites.values():
        yield from site_plans(subject, effects)
    for url, times in Counter(control.requests).items():
        for how in Break:
            for nth in sorted({1, times}):
                yield Plan(kind=Kind.CONNECT, answer=Broken(url, nth, how))
    for profile in Profile:
        if profile is not Profile.PLAIN and profile in profiles:
            yield Plan(profile)


@dataclass
class Sweep:
    """The runs of one program, and what they showed."""

    subject: Subject
    root: Path
    pool: ThreadPoolExecutor
    profiles: frozenset[Profile]
    controls: list[Run] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    excuses: set[str] = field(default_factory=set)
    total: int = 0

    def observe(self, case: Case, chosen: Sequence[Plan]) -> list[Run]:
        self.total += len(chosen)
        waiting = [
            self.pool.submit(observe, self.subject, case, plan, self.root) for plan in chosen
        ]
        return [run.result() for run in waiting]

    def run(self, case: Case) -> None:
        control, again = self.observe(case, [Plan(), Plan()])
        self.controls.append(control)
        if control.status != case.exit or "Traceback" in control.stderr:
            self.findings.append(Finding(Rule.BAD_CONTROL, case.name, "control", excerpt(control)))
            return
        if not same_result(control, again):
            self.findings.append(Finding(Rule.UNSTABLE, case.name, "control", excerpt(again)))
            return
        if broken := list(judge_outcome(self.subject, case, control)):
            self.findings += [
                Finding(rule, case.name, "control", detail) for rule, detail in broken
            ]
            return
        with tempfile.TemporaryDirectory(prefix="fault-sweep-") as directory:
            world = World(Path(directory).resolve(), Profile.PLAIN, self.subject.volatile)
            prepare(self.subject, case, world, self.root)
            trial = Trial(self.subject, case, control, state(world))
        chosen = list(plans(self.subject, control, self.profiles))
        for plan, run in zip(chosen, self.observe(case, chosen), strict=True):
            judge = judge_fault if plan.profile is Profile.PLAIN else judge_profile
            for rule, detail in judge(trial, plan, run):
                reason = excuse(self.subject, plan) if rule in EXCUSED else None
                if reason is None:
                    self.findings.append(Finding(rule, case.name, plan.label(), detail))
                else:
                    self.excuses.add(reason)


EXCUSED = frozenset({Rule.HIDDEN, Rule.TORN, Rule.LEFT_BEHIND, Rule.PARTIAL})


def excuse(subject: Subject, plan: Plan) -> str | None:
    """The reason in the case file that lets this failure change the result."""
    fault = plan.fault if plan.answer is None else plan.answer.how
    names = (f"{plan.function}:{fault}", plan.function, f":{fault}", plan.profile)
    return next((name for name in names if name in subject.degrades), None)


def judge_reach(subject: Subject, root: Path, controls: list[Run]) -> tuple[int, list[Finding]]:
    """Compare the effects that the source names with the effects that the cases had."""
    folder = (root / subject.program).resolve().parent
    lines: defaultdict[str, set[int]] = defaultdict(set)
    listed: set[tuple[str, str]] = set()
    for control in controls:
        for effect in control.effects:
            if effect["detail"] == "OUTSIDE":
                continue  # refused, and perhaps in another process
            module, _, line = effect["site"].rpartition(":")
            lines[module].add(int(line))
            if effect["kind"] == Kind.LIST:
                listed.add((module, function_of(effect)))
    names = (Path(subject.program).name, *subject.modules)
    written = [effect for name in names for effect in written_effects(folder / name, name)]
    missed = [
        effect
        for effect in written
        if not any(line in effect.lines for line in lines[effect.module])
        and not (effect.lazy and (effect.module, effect.function) in listed)
    ]
    findings = [
        Finding(
            Rule.UNREACHED,
            "",
            f"{effect.module}:{effect.lines.start}",
            f"{effect.function} {effect.call}",
        )
        for effect in missed
        if effect.function not in subject.unreached
    ]
    used = {effect.function for effect in missed}
    findings += [
        Finding(Rule.STALE_REASON, "", name, "each effect of this function is reached")
        for name in subject.unreached
        if name not in used
    ]
    return len(written), findings


def possible_profiles() -> frozenset[Profile]:
    """Some file systems, such as the one of macOS, refuse a name that is not UTF-8."""
    with tempfile.TemporaryDirectory(prefix="fault-sweep-") as directory:
        try:
            Path(directory, RAW_NAME).touch()
        except OSError:
            return frozenset(Profile) - {Profile.RAW_NAMES}
    return frozenset(Profile)


def sweep(
    subject: Subject, root: Path, jobs: int, profiles: frozenset[Profile] | None = None
) -> Report:
    possible = possible_profiles() if profiles is None else profiles
    skipped = tuple(profile for profile in Profile if profile not in possible)
    with ThreadPoolExecutor(jobs) as pool:
        runs = Sweep(subject, root, pool, possible)
        for case in subject.cases:
            runs.run(case)
    sites, unreached = judge_reach(subject, root, runs.controls)
    stale = [
        Finding(Rule.STALE_REASON, "", name, "no failure needs this reason")
        for name in subject.degrades
        if name not in runs.excuses and name not in skipped
    ]
    findings = (*runs.findings, *unreached, *stale)
    contained_by = Containment.KERNEL if fault_sandbox.kernel_limits() else Containment.PYTHON
    return Report(subject.program, sites, runs.total, contained_by, skipped, findings)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument(
        "--root", type=Path, default=Path(), help="the directory that programs are relative to"
    )
    _ = parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    _ = parser.add_argument("cases", type=Path, nargs="+", help="case files")
    options = parser.parse_args()
    root: Path = options.root
    paths: list[Path] = options.cases
    jobs: int = options.jobs
    try:
        subjects = [read_subject(path) for path in paths]
        reports = [sweep(subject, root.resolve(), jobs) for subject in subjects]
    except (CaseError, CertificateError, OSError) as error:
        print(json.dumps({"type": "UNUSABLE_CASE", "message": str(error)}))
        return 2
    held = all(not report.findings for report in reports)
    outcome = "HELD" if held else "FINDINGS"
    print(
        json.dumps({"type": outcome, "reports": [asdict(report) for report in reports]}, indent=2)
    )
    return 0 if held else 1


if __name__ == "__main__":
    raise SystemExit(main())
