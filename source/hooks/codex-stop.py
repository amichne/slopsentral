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
"""Adapt a check's exit status to Codex Stop without forwarding its payload.

Hook commands name both this adapter and the owning script so projections bundle
both. Ordinary script invocations retain their own CLI output and exit codes.
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import TypeGuard


class Outcome(str, Enum):
    COMPLETED = "completed"
    CHECK_FAILED = "check-failed"
    LAUNCH_FAILED = "launch-failed"
    INVALID_INPUT = "invalid-input"
    INVALID_OUTPUT = "invalid-output"
    CONTINUATION = "continuation-unresolved"


@dataclass(frozen=True)
class Advisory:
    count: int

    def __post_init__(self) -> None:
        if self.count < 0:
            msg = "advisory count must be a non-negative integer"
            raise ValueError(msg)


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    # Every value comes from `json.loads`, so its keys are strings.
    return isinstance(value, dict)


def response(outcome: Outcome | Advisory) -> dict[str, str]:
    if isinstance(outcome, Advisory):
        return {
            "systemMessage": f"codex-stop: stage=check outcome=completed advisory-findings={outcome.count}; review layout with the checker only when relevant. These heuristics do not prove a semantic defect."
        }
    evidence = f"codex-stop: stage=check outcome={outcome.value}"
    match outcome:
        case Outcome.COMPLETED:
            return {
                "systemMessage": evidence
                + "; command completed (may have skipped); no additional build proof claimed."
            }
        case Outcome.CONTINUATION:
            return {
                "systemMessage": evidence
                + "; checks not rerun on continuation. Report unresolved failures unless focused verification resolved them."
            }
        case (
            Outcome.CHECK_FAILED
            | Outcome.LAUNCH_FAILED
            | Outcome.INVALID_INPUT
            | Outcome.INVALID_OUTPUT
        ):
            return {
                "decision": "block",
                "reason": evidence
                + "; inspect the configured check and native reports, resolve the failure, or report the verification limit. Do not claim green without proof.",
            }


def requested(args: list[str], raw: str) -> list[str] | Outcome:
    """Return the check to start, or the outcome that stops the hook before it."""
    try:
        payload = json.loads(raw)
    except ValueError:
        return Outcome.INVALID_INPUT
    active = payload.get("stop_hook_active") if is_object(payload) else None
    if not isinstance(active, bool):
        return Outcome.INVALID_INPUT
    if active:
        return Outcome.CONTINUATION
    match args:
        case ["--", executable, *arguments]:
            return [executable, *arguments]
        case _:
            return Outcome.INVALID_INPUT


def completed(command: list[str]) -> Outcome:
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError:
        return Outcome.LAUNCH_FAILED
    return Outcome.COMPLETED if result.returncode == 0 else Outcome.CHECK_FAILED


def advised(command: list[str]) -> Outcome | Advisory:
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError:
        return Outcome.LAUNCH_FAILED
    return parse_summary(result.stdout) if result.returncode == 0 else Outcome.CHECK_FAILED


def parse_summary(raw: bytes) -> Outcome | Advisory:
    try:
        summary = json.loads(raw)
    except ValueError:
        return Outcome.INVALID_OUTPUT
    if (
        not is_object(summary)
        or summary.get("status") != "advisory"
        or summary.get("ok") is not True
    ):
        return Outcome.INVALID_OUTPUT
    count = summary.get("findingCount")
    # `type` and not `isinstance`: JSON `true` is not a count.
    return Advisory(count) if type(count) is int and count >= 0 else Outcome.INVALID_OUTPUT


def main() -> None:
    args = sys.argv[1:]
    advisory = args[:1] == ["--advisory"]
    try:
        raw = sys.stdin.read(1_048_577)
    except (ValueError, OSError):
        command: list[str] | Outcome = Outcome.INVALID_INPUT
    else:
        command = requested(args[1:] if advisory else args, raw)
    if isinstance(command, Outcome):
        outcome: Outcome | Advisory = command
    else:
        outcome = advised(command) if advisory else completed(command)
    print(json.dumps(response(outcome)))


if __name__ == "__main__":
    main()
