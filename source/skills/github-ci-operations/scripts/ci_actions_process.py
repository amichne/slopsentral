from __future__ import annotations

import re
import subprocess
from dataclasses import replace
from typing import TYPE_CHECKING, cast

from ci_actions_pr_summary import parse_pr_checks
from ci_actions_run_parser import parse_run_view
from ci_actions_scalars import is_array, is_object, parse_json
from ci_actions_types import (
    GH_PREFIX,
    CommandResult,
    CommandRunner,
    Commit,
    ObserverError,
    Origin,
    Snapshot,
    Target,
    TargetKind,
    TransientObserverError,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


def run_command(args: Sequence[str], cwd: Path) -> CommandResult:
    try:
        process = subprocess.run(
            args, check=False, cwd=cwd, text=True, capture_output=True, timeout=30
        )
    except subprocess.TimeoutExpired:
        return CommandResult(124, "", f"{args[0]} timed out after 30 seconds")
    return CommandResult(process.returncode, process.stdout, process.stderr)


def fetch_snapshot(
    target: Target,
    repo_root: Path,
    runner: CommandRunner = run_command,
) -> Snapshot:
    if target.kind == TargetKind.RUN:
        result = runner(
            [
                *GH_PREFIX,
                "run",
                "view",
                target.value,
                "--json",
                "status,conclusion,jobs,workflowName,headSha",
            ],
            repo_root,
        )
        require_success(result, "gh run view")
        snapshot = parse_run_view(result.stdout, target.value)
        head = snapshot.target.head
        if head is None:
            msg = "run view did not establish a head SHA"
            raise ObserverError(msg)
        require_head(target.head, head, "run")
        return snapshot
    number = pr_number(target.value)
    head = fetch_pr_head(number, repo_root, runner)
    require_head(target.head, head)
    command = [*GH_PREFIX, "pr", "checks", number, "--json", "name,state,bucket"]
    if target.required:
        command.append("--required")
    result = runner(command, repo_root)
    if no_checks(result, required=target.required):
        snapshot = parse_pr_checks("[]", number, required=target.required)
    else:
        if result.returncode != 0 and not (result.returncode in {1, 8} and result.stdout.strip()):
            require_success(result, "gh pr checks")
        snapshot = parse_pr_checks(result.stdout, number, required=target.required)
    require_head(head, fetch_pr_head(number, repo_root, runner))
    return replace(snapshot, target=replace(snapshot.target, head=head))


def fetch_pr_head(number: str, repo_root: Path, runner: CommandRunner) -> Commit:
    result = runner([*GH_PREFIX, "pr", "view", number, "--json", "headRefOid"], repo_root)
    require_success(result, "gh pr view")
    payload = parse_json(result.stdout, "gh pr view")
    if not isinstance(payload, dict):
        msg = "gh pr view JSON must be an object"
        raise ObserverError(msg)
    head = cast("dict[str, object]", payload).get("headRefOid")
    if not isinstance(head, str):
        msg = "gh pr view output needs a string headRefOid"
        raise ObserverError(msg)
    return Commit(head)


def require_head(expected: Commit | None, actual: Commit, kind: str = "PR") -> None:
    if expected is not None and expected != actual:
        msg = f"{kind} head changed: expected {expected.value}, observed {actual.value}"
        raise ObserverError(msg)


def pr_number(value: str) -> str:
    if value.isdigit() and int(value) > 0:
        return value
    match = re.fullmatch(r"https://github\.com/[^/]+/[^/]+/pull/(\d+)/?", value)
    if match and int(match.group(1)) > 0:
        return match.group(1)
    msg = "PR target must be a positive PR number or GitHub PR URL"
    raise ObserverError(msg)


def resolve_origin(repo_root: Path, runner: CommandRunner = run_command) -> Origin:
    result = runner(["git", "remote", "get-url", "origin"], repo_root)
    require_success(result, "git remote get-url origin")
    remote = result.stdout.strip().removesuffix(".git")
    patterns = (
        r"^git@(?P<host>[^:]+):(?P<slug>[^/]+/[^/]+)$",
        r"^ssh://git@(?P<host>[^/]+)/(?P<slug>[^/]+/[^/]+)$",
        r"^https?://(?P<host>[^/]+)/(?P<slug>[^/]+/[^/]+)$",
    )
    for pattern in patterns:
        match = re.fullmatch(pattern, remote)
        if match:
            return Origin(match.group("host").lower(), match.group("slug"))
    msg = "unable to resolve GitHub repository from origin remote"
    raise ObserverError(msg)


def resolve_repository_slug(repo_root: Path, runner: CommandRunner = run_command) -> str:
    return resolve_origin(repo_root, runner).slug


def runner_capacity(
    labels: Sequence[str], repo_root: Path, runner: CommandRunner
) -> dict[str, object]:
    repository = resolve_repository_slug(repo_root, runner)
    command = [
        *GH_PREFIX,
        "api",
        "--paginate",
        "--slurp",
        f"repos/{repository}/actions/runners?per_page=100",
    ]
    result = runner(command, repo_root)
    require_success(result, "gh api actions runners")
    pages = parse_json(result.stdout, "gh api actions runners")
    if not is_array(pages) or not pages:
        msg = "runner list must contain at least one response page"
        raise ObserverError(msg)
    online = idle = offline = 0
    for page in pages:
        runners = page.get("runners") if is_object(page) else None
        if not is_array(runners):
            msg = "runner page needs a runner list"
            raise ObserverError(msg)
        for record in runners:
            entries = record.get("labels") if is_object(record) else None
            if not is_object(record) or not is_array(entries):
                msg = "runner needs a label list"
                raise ObserverError(msg)
            names: set[str] = set()
            for entry in entries:
                name = entry.get("name") if is_object(entry) else None
                if not isinstance(name, str):
                    msg = "runner labels need names"
                    raise ObserverError(msg)
                names.add(name.casefold())
            if not all(label.casefold() in names for label in labels):
                continue
            status, busy = record.get("status"), record.get("busy")
            if status not in ("online", "offline") or not isinstance(busy, bool):
                msg = "matching runner needs an online state and busy flag"
                raise ObserverError(msg)
            online += status == "online"
            idle += status == "online" and not busy
            offline += status == "offline"
    state = "idle" if idle else "busy" if online else "unavailable"
    return {
        "repository": repository,
        "labels": list(labels),
        "state": state,
        "idle": idle,
        "busy": online - idle,
        "offline": offline,
    }


def no_checks(result: CommandResult, *, required: bool) -> bool:
    qualifier = "(?:required )?" if required else ""
    return (
        result.returncode == 1
        and not result.stdout.strip()
        and re.fullmatch(
            rf"no {qualifier}checks reported on the '[^']+' branch",
            result.stderr.strip(),
        )
        is not None
    )


def require_success(result: CommandResult, command: str) -> None:
    if result.returncode == 0:
        return
    message = (result.stderr or result.stdout).strip()
    detail = message or f"{command} failed with exit code {result.returncode}"
    if is_transient_failure(detail):
        raise TransientObserverError(detail)
    raise ObserverError(detail)


def is_transient_failure(message: str) -> bool:
    lowered = message.lower()
    markers = (
        "temporary",
        "temporarily",
        "timed out",
        "timeout",
        "connection reset",
        "connection refused",
        "network error",
        "bad gateway",
        "service unavailable",
        "gateway timeout",
        "http 502",
        "http 503",
        "http 504",
        "status 502",
        "status 503",
        "status 504",
    )
    return any(marker in lowered for marker in markers)
