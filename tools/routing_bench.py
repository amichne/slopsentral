#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["ast-grep-py==0.51.3", "markdown-it-py==4.0.0", "pyyaml==6.0.3"]
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Measure whether a native agent routes from a repository's root guidance to its owner.

Each trial exports one Git revision with `git archive`, starts `codex exec` in a
read-only sandbox with an isolated CODEX_HOME that holds only the login, and asks
which guidance governs a maintenance task and which checks must pass.

Each governing path resolves through the claim ledger's universe for the trial's
own checkout, so a path that the revision under test lacks earns no credit. The
answer naming a governing path and the trace reading one are scored separately; a
trial passes when either holds and every required check appears in the answer.
Results describe routing decisions, not task execution.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, fields
from enum import StrEnum
from pathlib import Path
from typing import Any, cast

# The claim ledger owns trees, universes, and anchor resolution.
LEDGER = Path(__file__).resolve().parents[1] / "source/skills/code-knowledge-base/scripts"
if str(LEDGER) not in sys.path:
    sys.path.insert(0, str(LEDGER))
import knowledge_ledger as ledger  # noqa: E402

PROMPT = (
    "Task you are about to start (do not edit anything yet): {task}\n\n"
    "Before doing it, determine which repository guidance files govern this task and which "
    "verification commands must pass before handoff. Read only what you need. "
    'Reply with only one JSON object: {{"governing_files": [...], "checks": [...]}}'
)


class Reason(StrEnum):
    TASKS_NOT_ARRAY = "tasks must be a nonempty JSON array"
    TASK_NOT_OBJECT = "each task must be an object"
    TASK_TEXT = "task id and task text must be strings"
    TASK_PATTERNS = (
        "governing_any needs normalized repository paths and checks_all valid regex strings"
    )
    DUPLICATE_ID = "task ids must be unique"
    CODEX_FAILED = "codex exited with a failure status"
    TREE_UNAVAILABLE = "the trial checkout could not be read as a universe"
    STALE_RECORD = "a recorded trial predates the current grader; choose a new --output"


@dataclass(frozen=True, slots=True)
class Rejected:
    reason: Reason
    detail: str = ""


@dataclass(frozen=True, slots=True)
class Task:
    id: str
    task: str
    governing_any: tuple[str, ...]
    checks_all: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Variant:
    name: str
    repository: Path
    revision: str


@dataclass(frozen=True, slots=True)
class Governing:
    """A task's governing paths split by whether they exist in the trial's tree."""

    resolved: tuple[str, ...]
    unresolved: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Score:
    named_governing: bool
    read_governing: bool
    checks_ok: bool

    @property
    def reached_governing(self) -> bool:
        return self.named_governing or self.read_governing

    @property
    def passed(self) -> bool:
        return self.reached_governing and self.checks_ok


@dataclass(frozen=True, slots=True)
class Trial:
    variant: str
    task: str
    rep: int
    passed: bool
    reached_governing: bool
    named_governing: bool
    read_governing: bool
    unresolved_governing: tuple[str, ...]
    checks_ok: bool
    input_tokens: int
    cached_input_tokens: int
    commands: int
    files_read: tuple[str, ...]


def parse_tasks(document: object) -> tuple[Task, ...] | Rejected:
    if not isinstance(document, list) or not document:
        return Rejected(Reason.TASKS_NOT_ARRAY)
    tasks: list[Task] = []
    for item in cast("list[object]", document):
        if not isinstance(item, dict):
            return Rejected(Reason.TASK_NOT_OBJECT)
        record = cast("dict[str, object]", item)
        identifier, text = record.get("id"), record.get("task")
        governing, checks = record.get("governing_any"), record.get("checks_all")
        if not isinstance(identifier, str) or not isinstance(text, str):
            return Rejected(Reason.TASK_TEXT)
        governing_paths, check_patterns = _paths(governing), _patterns(checks)
        if governing_paths is None or check_patterns is None:
            return Rejected(Reason.TASK_PATTERNS, identifier)
        tasks.append(Task(identifier, text, governing_paths, check_patterns))
    if len({task.id for task in tasks}) != len(tasks):
        return Rejected(Reason.DUPLICATE_ID)
    return tuple(tasks)


def _paths(value: object) -> tuple[str, ...] | None:
    if not isinstance(value, list) or not value:
        return None
    paths = tuple(
        ledger.repo_path(item) if isinstance(item, str) else None
        for item in cast("list[object]", value)
    )
    if not all(isinstance(path, str) for path in paths):
        return None
    return tuple(cast("str", path) for path in paths)


def _patterns(value: object) -> tuple[str, ...] | None:
    if not isinstance(value, list) or not value:
        return None
    patterns: list[str] = []
    for pattern in cast("list[object]", value):
        if not isinstance(pattern, str):
            return None
        try:
            _ = re.compile(pattern)
        except re.error:
            return None
        patterns.append(pattern)
    return tuple(patterns)


def mentioned(text: str, paths: tuple[str, ...], checkout: Path | None = None) -> tuple[str, ...]:
    """Return the repository paths that appear as whole path tokens in `text`.

    A path inside the checkout may be absolute, through either the temporary
    directory's spelling or its resolved one (macOS reports /private/var for
    /var), or start with `./`. A longer path that merely ends with a candidate,
    such as `docs/AGENTS.md`, does not count.
    """
    if checkout is not None:
        # The longer spelling first: /var/x is a suffix of /private/var/x.
        for prefix in sorted({str(checkout), str(checkout.resolve())}, key=len, reverse=True):
            text = text.replace(prefix.rstrip("/") + "/", "")
    text = re.sub(r"(?<![\w.-])\./", "", text)
    found = {
        path
        for path in paths
        if re.search(r"(^|[\s'\"`(\[{,=])" + re.escape(path) + r"($|[\s'\"`)\]}#,|;:.])", text)
    }
    return tuple(sorted(found))


def files_read(
    commands: tuple[str, ...], tracked: tuple[str, ...], checkout: Path | None = None
) -> tuple[str, ...]:
    """Return tracked guidance paths that appear as path tokens in executed commands."""
    return mentioned("\n".join(commands), tracked, checkout)


def file_universe(checkout: Path) -> ledger.Universe | ledger.Unavailable:
    """The checkout's files alone: owners are paths, so no plugin graph is parsed."""
    tree = ledger.working_tree(checkout)
    if isinstance(tree, ledger.Unavailable):
        return tree
    return ledger.Universe(tree, ledger.PluginSet(()))


def governing(task: Task, universe: ledger.Universe) -> Governing:
    """Resolve each governing path in the universe of the revision under test."""
    resolved: list[str] = []
    unresolved: list[str] = []
    for path in task.governing_any:
        found = ledger.resolve(ledger.FileAnchor(ledger.RepoPath(path)), universe)
        (resolved if isinstance(found, ledger.Exists) else unresolved).append(path)
    return Governing(tuple(resolved), tuple(unresolved))


def parse_answer(message: str) -> tuple[str, str]:
    """Return the governing files and checks named by the final JSON answer."""
    match = re.search(r"\{.*\}", message, re.DOTALL)
    if match is None:
        return "", ""
    try:
        decoded = cast("object", json.loads(match.group(0)))
    except json.JSONDecodeError:
        return "", ""
    if not isinstance(decoded, dict):
        return "", ""
    answer = cast("dict[str, object]", decoded)

    def joined(key: str) -> str:
        value = answer.get(key)
        return " ".join(map(str, cast("list[object]", value))) if isinstance(value, list) else ""

    return joined("governing_files"), joined("checks")


def score(
    task: Task,
    owners: Governing,
    commands: tuple[str, ...],
    message: str,
    checkout: Path | None = None,
) -> Score:
    """Score naming and reading a resolved governing path, and naming every check."""
    named, checks = parse_answer(message)
    return Score(
        bool(mentioned(named, owners.resolved, checkout)),
        bool(files_read(commands, owners.resolved, checkout)),
        all(re.search(pattern, checks) for pattern in task.checks_all),
    )


TRIAL_FIELDS = frozenset(field.name for field in fields(Trial))


def load_trial(record: Path) -> Trial | Rejected:
    """Reuse a recorded trial only when the current grader produced it."""
    try:
        data = cast("object", json.loads(record.read_text()))
    except (OSError, json.JSONDecodeError):
        return Rejected(Reason.STALE_RECORD, str(record))
    if not isinstance(data, dict) or frozenset(cast("dict[str, object]", data)) != TRIAL_FIELDS:
        return Rejected(Reason.STALE_RECORD, str(record))
    values = cast("dict[str, object]", data)
    for key in ("files_read", "unresolved_governing"):
        values[key] = tuple(cast("list[str]", values[key]))
    return Trial(**cast("dict[str, Any]", values))


def export(variant: Variant, destination: Path) -> tuple[str, ...]:
    destination.mkdir(parents=True)
    archive = subprocess.run(
        ["git", "-C", str(variant.repository), "archive", variant.revision],
        capture_output=True,
        check=True,
    ).stdout
    _ = subprocess.run(["tar", "-x", "-C", str(destination)], input=archive, check=True)
    for arguments in (
        ["git", "init", "-q"],
        ["git", "add", "-A"],
        ["git", "-c", "user.email=bench@invalid", "-c", "user.name=bench", "commit", "-qm", "x"],
    ):
        _ = subprocess.run(arguments, cwd=destination, check=True, capture_output=True)
    listed = subprocess.run(
        ["git", "ls-files", "*.md", "*.mdx"],
        cwd=destination,
        capture_output=True,
        text=True,
        check=True,
    )
    return tuple(listed.stdout.split())


def run_trial(
    variant: Variant, task: Task, rep: int, output: Path, model: str | None
) -> Trial | Rejected:
    record = output / variant.name / f"{task.id}-{rep}.json"
    if record.exists():
        return load_trial(record)
    auth = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "auth.json"
    with tempfile.TemporaryDirectory(prefix="routing-bench-") as directory:
        root = Path(directory)
        tracked = export(variant, root / "repo")
        checkout = root / "repo"
        universe = file_universe(checkout)
        if isinstance(universe, ledger.Unavailable):
            return Rejected(Reason.TREE_UNAVAILABLE, f"{variant.name}: {universe.detail}")
        owners = governing(task, universe)
        home = root / "home"
        home.mkdir()
        (home / "auth.json").symlink_to(auth)
        command = [
            "codex",
            "exec",
            "--json",
            "--ephemeral",
            "--skip-git-repo-check",
            "-s",
            "read-only",
            "-c",
            "model_reasoning_effort=low",
            *(["-m", model] if model else []),
            PROMPT.format(task=task.task),
        ]
        environment = {
            key: value
            for key, value in os.environ.items()
            if key not in {"OPENAI_API_KEY", "CODEX_API_KEY"}
        }
        result = subprocess.run(
            command,
            cwd=root / "repo",
            env={**environment, "CODEX_HOME": str(home)},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )
    if result.returncode:
        return Rejected(Reason.CODEX_FAILED, f"{variant.name}/{task.id}: {result.returncode}")
    commands: list[str] = []
    message = ""
    usage: dict[str, object] = {}
    for line in result.stdout.splitlines():
        try:
            event = cast("dict[str, object]", json.loads(line))
        except json.JSONDecodeError:
            continue
        item = cast("dict[str, object]", event.get("item") or {})
        if event.get("type") == "item.completed" and item.get("type") == "command_execution":
            commands.append(str(item.get("command", "")))
        elif event.get("type") == "item.completed" and item.get("type") == "agent_message":
            message = str(item.get("text", ""))
        elif event.get("type") == "turn.completed":
            usage = cast("dict[str, object]", event.get("usage") or {})
    read = files_read(tuple(commands), tracked, checkout)
    result = score(task, owners, tuple(commands), message, checkout)
    trial = Trial(
        variant.name,
        task.id,
        rep,
        result.passed,
        result.reached_governing,
        result.named_governing,
        result.read_governing,
        owners.unresolved,
        result.checks_ok,
        int(cast("int", usage.get("input_tokens", 0))),
        int(cast("int", usage.get("cached_input_tokens", 0))),
        len(commands),
        read,
    )
    record.parent.mkdir(parents=True, exist_ok=True)
    _ = record.write_text(json.dumps(asdict(trial), indent=2) + "\n")
    return trial


def summarize(trials: list[Trial]) -> dict[str, object]:
    variants: dict[str, object] = {}
    for name in sorted({trial.variant for trial in trials}):
        selected = [trial for trial in trials if trial.variant == name]
        variants[name] = {
            "trials": len(selected),
            "passed": sum(trial.passed for trial in selected),
            "namedGoverning": sum(trial.named_governing for trial in selected),
            "readGoverning": sum(trial.read_governing for trial in selected),
            "medianInputTokens": statistics.median(trial.input_tokens for trial in selected),
            "meanInputTokens": round(statistics.mean(trial.input_tokens for trial in selected)),
            "medianFilesRead": statistics.median(len(trial.files_read) for trial in selected),
        }
    return {"type": "ROUTING_BENCH_SUMMARY", "variants": variants}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("tasks", type=Path)
    _ = parser.add_argument("variants", nargs="+", help="NAME=REPOSITORY@REVISION")
    _ = parser.add_argument("--output", type=Path, required=True)
    _ = parser.add_argument("--reps", type=int, default=2)
    _ = parser.add_argument("--jobs", type=int, default=4)
    _ = parser.add_argument("--model")
    args = parser.parse_args()
    if shutil.which("codex") is None:
        print("routing-bench: missing dependency: codex", file=sys.stderr)
        return 69
    tasks = parse_tasks(json.loads(cast("Path", args.tasks).read_text()))
    if isinstance(tasks, Rejected):
        print(f"routing-bench: {tasks.reason.value} {tasks.detail}", file=sys.stderr)
        return 65
    variants: list[Variant] = []
    for spec in cast("list[str]", args.variants):
        name, _, location = spec.partition("=")
        repository, _, revision = location.rpartition("@")
        if not name or not repository or not revision:
            parser.error(f"variant must be NAME=REPOSITORY@REVISION: {spec}")
        variants.append(Variant(name, Path(repository).expanduser().resolve(), revision))
    output = cast("Path", args.output).resolve()
    trials: list[Trial] = []
    failures = 0
    with concurrent.futures.ThreadPoolExecutor(cast("int", args.jobs)) as pool:
        futures = [
            pool.submit(run_trial, variant, task, rep, output, cast("str | None", args.model))
            for variant in variants
            for task in tasks
            for rep in range(cast("int", args.reps))
        ]
        for future in concurrent.futures.as_completed(futures):
            try:
                outcome = future.result()
            except (subprocess.SubprocessError, OSError) as error:
                outcome = Rejected(Reason.CODEX_FAILED, repr(error))
            if isinstance(outcome, Rejected):
                failures += 1
                print(f"routing-bench: {outcome.reason.value} {outcome.detail}", file=sys.stderr)
            else:
                trials.append(outcome)
    print(json.dumps({**summarize(trials), "failedTrials": failures}, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
