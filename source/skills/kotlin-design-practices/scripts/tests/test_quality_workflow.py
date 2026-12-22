"""Prove what the workflow template declares. GitHub Actions does not run here."""

import json
import re
import subprocess
from pathlib import Path
from typing import cast

import pytest
import yaml

ASSETS = Path(__file__).resolve().parents[2] / "assets/ci"
WORKFLOW = ASSETS / "kotlin-quality.yml"

type Json = dict[str, object]


def workflow() -> Json:
    # YAML 1.1 reads the bare key `on` as a boolean. Quote it, as GitHub reads it.
    text = WORKFLOW.read_text(encoding="utf-8").replace("\non:\n", '\n"on":\n')
    return cast("Json", yaml.safe_load(text))


def steps(job: str) -> list[dict[str, str]]:
    jobs = cast("dict[str, dict[str, list[dict[str, str]]]]", workflow()["jobs"])
    return jobs[job]["steps"]


def named(job: str, name: str) -> dict[str, str]:
    (step,) = (step for step in steps(job) if step.get("name") == name)
    return step


def bash(script: str, directory: Path, **environment: str) -> subprocess.CompletedProcess[str]:
    path = f"{directory}:/usr/bin:/bin"
    return subprocess.run(
        ["bash", "-eo", "pipefail", "-c", script],
        capture_output=True,
        check=False,
        text=True,
        env={"PATH": path, "RUNNER_TEMP": str(directory), **environment},
    )


def test_untrusted_code_gets_no_authority() -> None:
    document = workflow()
    assert document["permissions"] == {"contents": "read"}
    assert set(cast("Json", document["on"])) == {"pull_request", "push"}
    assert "secrets." not in WORKFLOW.read_text(encoding="utf-8")


def test_every_action_is_pinned_to_a_commit() -> None:
    used = [
        step["uses"] for job in ("syntax", "references") for step in steps(job) if "uses" in step
    ]
    assert used
    assert [name for name in used if not re.search(r"@[0-9a-f]{40}$", name)] == []


def test_only_a_push_saves_a_seed() -> None:
    writers = [step for step in steps("references") if "actions/cache" in step.get("uses", "")]
    restore, save = writers
    assert restore["uses"].startswith("actions/cache/restore@")
    assert save["uses"].startswith("actions/cache/save@")
    for step in (named("references", "Export the seed"), save):
        assert "github.event_name == 'push'" in step["if"]
    restored, saved = cast("Json", restore["with"]), cast("Json", save["with"])
    assert restored["path"] == saved["path"]


@pytest.mark.parametrize("commit", ["", "main", "abc123"])
def test_unpinned_toolkit_stops_both_jobs(tmp_path: Path, commit: str) -> None:
    for job in ("syntax", "references"):
        script = named(job, "Require a pinned toolkit")["run"]
        assert steps(job)[0]["run"] == script
        result = bash(script, tmp_path, TOOLKIT_COMMIT=commit)
        assert result.returncode == 2
        assert "MISSING_ENV" in result.stdout
        assert bash(script, tmp_path, TOOLKIT_COMMIT="a" * 40).returncode == 0


@pytest.mark.parametrize(
    ("code", "report", "expected"),
    [
        (0, {"type": "CLEAN"}, 0),
        (1, {"type": "FINDINGS"}, 1),
        (2, {"type": "UNPARSED_SOURCE"}, 2),
        (2, {"type": "NO_KOTLIN_FILES", "paths": []}, 0),
        (2, {"type": "NO_KOTLIN_FILES", "paths": ["."]}, 2),
        (2, None, 2),
    ],
)
def test_lint_step_passes_only_clean_or_no_change(
    tmp_path: Path, code: int, report: Json | None, expected: int
) -> None:
    text = "" if report is None else json.dumps(report)
    uv = tmp_path / "uv"
    _ = uv.write_text(f"#!/bin/bash\nprintf '%s' '{text}'\nexit {code}\n", encoding="utf-8")
    uv.chmod(0o755)
    script = named("syntax", "Lint the added lines")["run"]
    summary = str(tmp_path / "summary")
    result = bash(script, tmp_path, BASE_SHA="base", GITHUB_STEP_SUMMARY=summary)
    assert result.returncode == expected, result.stderr


@pytest.mark.parametrize("code", [0, 1, 2])
def test_edge_step_keeps_the_exit_status(tmp_path: Path, code: int) -> None:
    uv = tmp_path / "uv"
    _ = uv.write_text(f"#!/bin/bash\necho '{{}}'\nexit {code}\n", encoding="utf-8")
    uv.chmod(0o755)
    script = named("references", "Check the forbidden reference edges")["run"]
    summary = str(tmp_path / "summary")
    result = bash(script, tmp_path, REFERENCE_RULES="edges.json", GITHUB_STEP_SUMMARY=summary)
    assert result.returncode == code, result.stderr
