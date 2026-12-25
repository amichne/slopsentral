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
from dataclasses import dataclass
from enum import Enum
import subprocess
import sys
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
            raise ValueError("advisory count must be a non-negative integer")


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


def main() -> None:
    outcome: Outcome | Advisory
    args = sys.argv[1:]
    advisory = args[:1] == ["--advisory"]
    if advisory:
        args = args[1:]
    try:
        payload = json.loads(sys.stdin.read(1_048_577))
    except (ValueError, OSError):
        outcome = Outcome.INVALID_INPUT
    else:
        active = payload.get("stop_hook_active") if is_object(payload) else None
        if not isinstance(active, bool):
            outcome = Outcome.INVALID_INPUT
        elif active:
            outcome = Outcome.CONTINUATION
        elif len(args) < 2 or args[0] != "--":
            outcome = Outcome.INVALID_INPUT
        else:
            try:
                result = subprocess.run(
                    args[1:],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE if advisory else subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
            except OSError:
                outcome = Outcome.LAUNCH_FAILED
            else:
                outcome = Outcome.COMPLETED if result.returncode == 0 else Outcome.CHECK_FAILED
                if advisory and result.returncode == 0:
                    try:
                        summary = json.loads(result.stdout)
                        count = summary.get("findingCount") if is_object(summary) else None
                        # `type` and not `isinstance`: JSON `true` is not a count.
                        if (
                            not is_object(summary)
                            or summary.get("status") != "advisory"
                            or summary.get("ok") is not True
                            or type(count) is not int
                        ):
                            outcome = Outcome.INVALID_OUTPUT
                        else:
                            outcome = Advisory(count)
                    except ValueError:
                        outcome = Outcome.INVALID_OUTPUT
    print(json.dumps(response(outcome)))


if __name__ == "__main__":
    main()
