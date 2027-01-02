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
"""Capture explicit Gradle verification evidence without shell transport."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path


def run(wrapper: Path, repo: Path, arguments: list[str], log_dir: Path) -> tuple[int, str, str]:
    """Run Gradle with its output in a new log. Return the status, the log's name and its text."""
    log_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".log", prefix="gradle-", dir=log_dir, delete=False
    ) as log:
        result = subprocess.run(
            [str(wrapper), "--no-daemon", "--console=plain", *arguments],
            cwd=repo,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=False,
        )
    return result.returncode, log.name, Path(log.name).read_text(errors="replace")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--repo", type=Path, default=Path.cwd())
    _ = parser.add_argument("--task", required=True)
    _ = parser.add_argument("--log-dir", type=Path)
    args, extra = parser.parse_known_args()
    if extra[:1] == ["--"]:
        extra = extra[1:]
    repo = args.repo.resolve()
    wrapper = repo / "gradlew"
    if not wrapper.is_file() or not os.access(wrapper, os.X_OK):
        print(json.dumps({"type": "WRAPPER_UNAVAILABLE"}))
        return 2
    log_dir = args.log_dir or repo / ".agent-turn/kotlin-gradle-validation/logs"
    started = time.monotonic_ns()
    try:
        status, log_file, text = run(wrapper, repo, [args.task, *extra], log_dir)
    except OSError as error:
        # No log or no start means that no Gradle result exists.
        print(json.dumps({"type": "RUN_UNAVAILABLE", "detail": str(error)}))
        return 2
    duration = (time.monotonic_ns() - started) // 1_000_000
    diagnostics: list[str] = re.findall(r"(?m)^e: .+$", text)[:3]
    failure_summary = " ".join(diagnostics + text.splitlines()[-12:])[:800] if status else None
    payload: dict[str, object] = {
        "ok": status == 0,
        "repoRoot": str(repo),
        "task": args.task,
        "extraArgs": extra,
        "exitCode": status,
        "durationMs": duration,
        "gradleExecutable": str(wrapper),
        "logFile": log_file,
        "tasksExecuted": len(re.findall(r"(?m)^> Task ", text)),
        "tasksUpToDate": len(re.findall(r"(?m)UP-TO-DATE$", text)),
        "tasksFromCache": len(re.findall(r"(?m)FROM-CACHE$", text)),
        "buildSuccessful": status == 0 and "BUILD SUCCESSFUL" in text,
        "testTaskDetected": bool(re.search(r"(?:^|:)(test|check)\b", args.task, re.IGNORECASE)),
        "failureSummary": failure_summary,
    }
    print(json.dumps(payload))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
