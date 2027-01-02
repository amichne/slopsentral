"""Stand in for a command such as `git`: run the real one, except where a rule says otherwise.

`fault_sweep.py` and a test install this file under the name of the command, first on `PATH`. Every call
without a rule is the real command, so the stand-in cannot differ from it. `TOOL_LOG` receives one JSON line
for each call, for assertions. `TOOL_RULES` names a JSON array of rules:

    [{"tool": "git", "arguments": ["fetch"], "fault": "FAILED", "times": 1,
      "exit": 128, "stderr": "fatal: unable to access"}]

A rule applies when the call has all its `arguments` in that order. `times` is the number of calls that it
changes, and 0 means every call. The faults are `FAILED` (the command does nothing and reports an error) and `DIED` (the
command does its work, prints half of its output, and is killed).
"""

import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from typing import TypeGuard

NOT_FOUND = 127


def is_array(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def integer(value: object, default: int) -> int:
    return value if isinstance(value, int) else default


def applies(rule: dict[str, object], tool: str, arguments: list[str]) -> bool:
    wanted = rule.get("arguments", [])
    rest = iter(arguments)
    return (
        rule.get("tool") == tool and is_array(wanted) and all(str(word) in rest for word in wanted)
    )


def take(location: str, tool: str, arguments: list[str]) -> dict[str, object] | None:
    """Find the rule for this call and count its use. Concurrent calls take turns."""
    if not Path(location).is_file():
        return None
    with Path(location).open("r+", encoding="utf-8") as stream:
        _ = fcntl.flock(stream, fcntl.LOCK_EX)
        rules: list[dict[str, object]] = json.loads(stream.read() or "[]")
        for rule in rules:
            if applies(rule, tool, arguments):
                left = integer(rule.get("times"), 0)
                kept = [other for other in rules if other is not rule or left != 1]
                taken = dict(rule)
                rule["times"] = max(left - 1, 0)
                _ = stream.seek(0)
                _ = stream.truncate()
                _ = stream.write(json.dumps(kept))
                return taken
    return None


def main() -> int:
    here = Path(sys.argv[0]).absolute()
    tool, arguments = here.name, sys.argv[1:]
    others = [entry for entry in os.environ["PATH"].split(os.pathsep) if Path(entry) != here.parent]
    real = shutil.which(tool, path=os.pathsep.join(others))
    rule = take(os.environ.get("TOOL_RULES", ""), tool, arguments)
    fault = "REAL" if rule is None else str(rule["fault"])
    if log := os.environ.get("TOOL_LOG", ""):
        line = json.dumps({"tool": tool, "arguments": arguments, "fault": fault})
        with Path(log).open("a", encoding="utf-8") as stream:
            _ = stream.write(line + "\n")
    if real is None:
        print(f"{tool}: command not found", file=sys.stderr)
        return NOT_FOUND
    if rule is None:
        os.execv(real, [real, *arguments])  # noqa: S606 -- the caller asked for this command
    if fault == "FAILED":
        print(rule.get("stderr", f"fatal: injected failure of {tool}"), file=sys.stderr)
        return integer(rule.get("exit"), 128)
    output = subprocess.run([real, *arguments], stdout=subprocess.PIPE, check=False).stdout
    _ = sys.stdout.buffer.write(output[: len(output) // 2])
    _ = sys.stdout.flush()
    _ = signal.raise_signal(signal.SIGKILL)
    return NOT_FOUND


if __name__ == "__main__":
    raise SystemExit(main())
