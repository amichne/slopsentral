"""`copilot-answer`: what the session start hook prints for each host."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

HOOK = "hooks/inject-instruction-context.py"
TEXT = "Lead with the result.\n\nState each point once."
SELECT = ("--instruction", "agent-conduct")
LIMIT = 16 * 1024 * 1024
NO_POLICY = ("--instruction", "kotlin-engineering")


def answer(
    event: dict[str, object] | bytes, *given: str, user: str | None = None
) -> tuple[int, str, str]:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "hooks").mkdir()
        (root / "instructions").mkdir()
        _ = shutil.copy(Path.cwd() / HOOK, root / HOOK)
        _ = (root / "instructions/agent-conduct.md").write_text(TEXT + "\n")
        place = root / "user.md"
        if user is not None:
            _ = place.write_text(user)
        data = event if isinstance(event, bytes) else json.dumps(event).encode()
        done = subprocess.run(
            [sys.executable, "-B", str(root / HOOK), *(given or SELECT)],
            input=data,
            capture_output=True,
            check=False,
            timeout=30,
            env={"SLOPSENTRAL_USER_INSTRUCTIONS": str(place), "PATH": "/usr/bin:/bin"},
        )
    return done.returncode, done.stdout.decode(), done.stderr.decode()


def start(**more: object) -> dict[str, object]:
    return {"hook_event_name": "SessionStart", "session_id": "s", "source": "startup", **more}


CLAUDE: dict[str, object] = start(transcript_path="/t.jsonl")
CODEX: dict[str, object] = start(transcript_path=None)
COPILOT: dict[str, object] = start(timestamp="2026-12-31T00:00:00Z")
NESTED = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": TEXT}}


def _printed(event: dict[str, object] | bytes, *given: str) -> Any:  # noqa: ANN401 - decoded JSON
    code, out, _ = answer(event, *given)
    return json.loads(out) if code == 0 else None


def copilot_failure() -> bool:
    code, out, errors = answer(COPILOT, *NO_POLICY)
    return code == 2 and not out.strip() and "POLICY_UNAVAILABLE" in errors  # noqa: PLR2004


def nested_failure() -> bool:
    found = _printed(CLAUDE, *NO_POLICY)
    return found["continue"] is False and "POLICY_UNAVAILABLE" in found["stopReason"]


def unknown() -> bool:
    found = _printed(start())
    return found["continue"] is False and "UNKNOWN_HOST" in found["stopReason"]


def sized(size: int) -> bytes:
    """An event of Copilot with exactly `size` bytes."""
    empty = len(json.dumps(COPILOT | {"initial_prompt": ""}))
    return json.dumps(COPILOT | {"initial_prompt": "x" * (size - empty)}).encode()


def too_large() -> bool:
    found = _printed(sized(LIMIT + 1))
    return found["continue"] is False and "EVENT_TOO_LARGE" in found["stopReason"]


def warnings() -> bool:
    """A user file that is too large: a member for the nested hosts, and stderr for Copilot."""
    flag = "--user-instructions"
    _, out, _ = answer(CLAUDE, *SELECT, flag, user="x" * 9000)
    nested = "were not delivered" in json.loads(out)["systemMessage"]
    code, out, errors = answer(COPILOT, *SELECT, flag, user="x" * 9000)
    only = json.loads(out) == {"additionalContext": TEXT}
    return nested and code == 0 and only and "were not delivered" in errors


PARTS = {
    "claude": lambda: _printed(CLAUDE) == NESTED,
    "codex": lambda: _printed(CODEX) == NESTED,
    "claude_with_timestamp": lambda: (
        _printed(CLAUDE | {"timestamp": "2026-12-31T00:00:00Z"}) == NESTED
    ),
    "codex_with_timestamp": lambda: (
        _printed(CODEX | {"timestamp": "2026-12-31T00:00:00Z"}) == NESTED
    ),
    "copilot": lambda: _printed(COPILOT) == {"additionalContext": TEXT},
    "copilot_new": lambda: _printed(COPILOT | {"source": "new"}) == {"additionalContext": TEXT},
    "copilot_failure": copilot_failure,
    "nested_failure": nested_failure,
    "unknown": unknown,
    "number_timestamp": lambda: (
        "UNKNOWN_HOST" in str(_printed(start(timestamp=5)).get("stopReason"))
    ),
    "at_the_limit": lambda: _printed(sized(LIMIT)) == {"additionalContext": TEXT},
    "over_the_limit": too_large,
    "warnings": warnings,
}
