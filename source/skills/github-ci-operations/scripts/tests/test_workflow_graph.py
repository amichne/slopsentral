import json
import shutil
import subprocess
import sys
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import TypeGuard

import jsonschema
import pytest

SKILL = Path(__file__).resolve().parents[2]
SCRIPTS = SKILL / "scripts"
FIXTURES = Path(__file__).resolve().parent / "fixtures/workflow-graph"
SCHEMA = SKILL / "references/workflow-graph-model.schema.json"
sys.path.insert(0, str(SCRIPTS))

import ci_workflow_model as model  # noqa: E402 -- the import needs the path above
import workflow_graph as graph  # noqa: E402 -- the import needs the path above

VALIDATE = (
    "validate-source.yml",
    "validate-source-50736054495.json",
    "validate-source-50877644247.json",
)
PUBLISH = (
    "publish-harnesses.yml",
    "publish-harnesses-50877644180.json",
    "publish-harnesses-50874523781.json",
)

type Derive = Callable[..., "Result"]


def is_map(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def is_list(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


class Result:
    def __init__(self, code: int, document: object) -> None:
        self.code: int = code
        self.document: object = document

    def at(self, *path: str | int) -> object:
        value = self.document
        for step in path:
            if isinstance(step, int):
                assert is_list(value)
                value = value[step]
            else:
                assert is_map(value)
                value = value[step]
        return value

    @property
    def verdict(self) -> tuple[int, object]:
        return self.code, self.at("type")


def derive(workflow: Path, *jobs: Path) -> Result:
    outcome, evidence = graph.examine(workflow, jobs)
    # The JSON round trip proves that every value has a JSON form.
    return Result(graph.exit_code(outcome), json.loads(json.dumps({"type": outcome, **evidence})))


def fixture(workflow: str, *jobs: str) -> Result:
    return derive(FIXTURES / workflow, *(FIXTURES / name for name in jobs))


def record(name: str, seconds: int = 10, **changes: object) -> dict[str, object]:
    return {
        "id": zlib.crc32(name.encode()),
        "run_id": 7,
        "run_attempt": 1,
        "head_sha": "a" * 40,
        "workflow_name": "CI",
        "name": name,
        "status": "completed",
        "conclusion": "success",
        "started_at": "2026-12-21T00:00:00Z",
        "completed_at": f"2026-12-21T00:00:{seconds:02}Z",
        **changes,
    }


@pytest.fixture
def inline(tmp_path: Path) -> Derive:
    """Derive the graph of a `jobs` text and of the records of one run."""

    def run(jobs: str, *records: dict[str, object], head: str = "name: CI\non: push\n") -> Result:
        workflow = tmp_path / "a workflow é.yml"
        _ = workflow.write_text(f"{head}jobs:\n{jobs}", encoding="utf-8")
        if not records:
            return derive(workflow)
        response = tmp_path / "jobs.json"
        _ = response.write_text(json.dumps({"total_count": len(records), "jobs": list(records)}))
        return derive(workflow, response)

    return run


def test_command_feeds_the_real_model_checker(tmp_path: Path) -> None:
    uv = shutil.which("uv")
    assert uv is not None
    workflow, *jobs = (FIXTURES / name for name in PUBLISH)
    derived = subprocess.run(
        [
            *(uv, "run", "--locked", "--script", SCRIPTS / "workflow_graph.py"),
            *("--workflow", workflow, "--jobs", jobs[0], "--jobs", jobs[1]),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    result = Result(derived.returncode, json.loads(derived.stdout))
    assert result.verdict == (0, "GRAPH_COMPLETE")
    document = tmp_path / "model.json"
    _ = document.write_text(json.dumps(result.at("model")))
    checked = subprocess.run(
        [sys.executable, SCRIPTS / "ci_workflow_model.py", document],
        capture_output=True,
        text=True,
        check=False,
    )
    verdict = Result(checked.returncode, json.loads(checked.stdout))
    assert (verdict.code, verdict.at("status")) == (0, "provisional")
    assert verdict.at("baseline", "criticalPathSeconds") == result.at("critical_path", "seconds")
    assert verdict.at("baseline", "criticalPathTaskIds") == result.at("critical_path", "task_ids")
    assert verdict.at("baseline", "taskCount") == 6


@pytest.mark.parametrize("names", [VALIDATE, PUBLISH])
def test_complete_model_meets_its_schema(names: tuple[str, ...]) -> None:
    result = fixture(*names)
    assert result.at("model_gaps") == []
    jsonschema.validate(result.at("model"), json.loads(SCHEMA.read_text(encoding="utf-8")))


def test_validate_source_runs() -> None:
    result = fixture(*VALIDATE)
    assert result.verdict == (0, "GRAPH_COMPLETE")
    assert result.at("critical_path", "task_ids") == ["validate", "pi-candidate"]
    # validate took 414 s and 362 s. pi-candidate took 63 s and 54 s.
    assert result.at("critical_path", "seconds") == 388 + 58.5
    assert result.at("jobs", 0, "tasks", 0, "duration", "sample_count") == 2
    assert result.at("workflow_duration", "median_seconds") == 449
    assert result.at("workflow", "triggers") == ["pull_request", "push", "workflow_dispatch"]
    assert result.at("jobs", 1, "needs") == ["validate"]
    assert result.at("jobs", 1, "timeout_minutes") == 20
    assert result.at("jobs", 1, "permissions") == {"contents": "read", "actions": "read"}
    assert result.at("jobs", 0, "uploads") == [
        "marketplace-candidate-${{ github.event.pull_request.head.sha || github.sha }}"
        "-${{ github.run_attempt }}"
    ]


def test_matrix_cells_keep_their_own_samples_and_slack() -> None:
    result = fixture(*PUBLISH)
    assert result.at("jobs", 1, "matrix_size") == 4
    assert result.at("critical_path", "task_ids") == [
        "validate",
        "publish/codex-harness-codex",
        "publish-main",
    ]
    # codex has a median of 26 s, and amp has a median of 23 s.
    assert result.at("critical_path", "slack_seconds", "publish/amp-harness-amp") == 3
    assert result.at("critical_path", "slack_seconds", "publish-main") == 0
    assert result.at("model", "baseline", "tasks", 1, "outputs") == [
        "check:publish/codex-harness-codex",
        "artifact:marketplace-codex",
    ]
    assert result.at("model", "baseline", "fanoutGateTaskIds") == ["validate"]


def test_a_skipped_job_is_unmeasured() -> None:
    skipped = fixture("release-pi.yml", "release-pi-50875762437-skipped.json")
    assert skipped.verdict == (1, "GRAPH_UNMEASURED")
    assert skipped.at("unmeasured") == ["release"]
    assert skipped.at("critical_path") is None
    assert skipped.at("jobs", 1, "tasks", 0, "duration") is None
    assert skipped.at("jobs", 1, "tasks", 0, "excluded") == {"NOT_SUCCESSFUL": 1}
    assert skipped.at("runs", 0, "workflow_duration_excluded") == "JOB_WITHOUT_DURATION"
    with pytest.raises(model.ModelError):
        _ = model.compare_document(skipped.at("model"))

    both = fixture(
        "release-pi.yml", "release-pi-50875762437-skipped.json", "release-pi-50878972760.json"
    )
    assert both.verdict == (0, "GRAPH_COMPLETE")
    assert both.at("workflow_duration", "sample_count") == 1
    assert both.at("jobs", 1, "if") == "needs.select.outputs.release == 'true'"


def test_a_skipped_matrix_keeps_its_raw_name() -> None:
    result = fixture("publish-harnesses.yml", "publish-harnesses-48868983365-failed.json")
    assert result.verdict == (1, "GRAPH_UNMEASURED")
    assert result.at("jobs", 1, "observed_names") == [
        {
            "name": "Publish ${{ matrix.harness }}",
            "duration": None,
            "excluded": {"NOT_SUCCESSFUL": 1},
        }
    ]


def test_no_run_records_leave_every_job_unmeasured() -> None:
    result = fixture("validate-source.yml")
    assert result.verdict == (1, "GRAPH_UNMEASURED")
    assert result.at("unmeasured") == ["validate", "pi-candidate"]
    assert result.at("workflow_duration") is None


def test_run_of_another_workflow() -> None:
    result = fixture("publish-harnesses.yml", "validate-source-50877644247.json")
    assert result.verdict == (2, "UNMATCHED_RUN")
    assert result.at("reason") == "WORKFLOW_NAME"
    assert result.at("declared_names") == ["Publish Harnesses"]


ONE = "  a: {runs-on: x}\n"
TWINS = "  a: {name: same, runs-on: x}\n  b: {name: same, runs-on: x}\n"


@pytest.mark.parametrize(
    ("jobs", "name", "reason"),
    [(ONE, "b", "UNKNOWN_JOB"), (ONE, "a (1)", "UNKNOWN_JOB"), (TWINS, "same", "AMBIGUOUS_JOB")],
)
def test_run_with_other_jobs(inline: Derive, jobs: str, name: str, reason: str) -> None:
    result = inline(jobs, record(name))
    assert result.verdict == (2, "UNMATCHED_RUN")
    assert result.at("reason") == reason
    assert result.at("observed_names") == [name]


@pytest.mark.parametrize(
    ("jobs", "reason"),
    [
        ("  a: {runs-on: x}\n  a: {runs-on: y}\n", "DUPLICATE_KEY"),
        ("  a: {runs-on: x}\n  A: {runs-on: y}\n", "DUPLICATE_KEY"),
        ("  a: {runs-on: x, needs: b}\n", "UNKNOWN_NEED"),
        ("  a: {runs-on: x, needs: a}\n", "NEEDS_CYCLE"),
        ("  a: {runs-on: x, needs: b}\n  b: {runs-on: x, needs: [a]}\n", "NEEDS_CYCLE"),
        ("  a: {needs: []}\n", "MALFORMED_JOB"),
        ("  a: {runs-on: x, uses: ./w.yml}\n", "MALFORMED_JOB"),
        ("  a b: {runs-on: x}\n", "MALFORMED_JOB"),
        ("  a: {runs-on: x, needs: 3}\n", "MALFORMED_JOB"),
        ("  a: {runs-on: x, strategy: {matrix: {v: []}}}\n", "MALFORMED_MATRIX"),
        ("  a: {runs-on: x, strategy: {matrix: {include: 3}}}\n", "MALFORMED_MATRIX"),
        ("  a: &a {runs-on: x}\n  b: {<<: *a}\n", "UNSUPPORTED_MERGE_KEY"),
        ("  a: &a {runs-on: *a}\n", "MALFORMED_YAML"),
        ("  a: [\n", "MALFORMED_YAML"),
        ("  {}\n", "NOT_A_WORKFLOW"),
    ],
)
def test_invalid_workflow(inline: Derive, jobs: str, reason: str) -> None:
    result = inline(jobs)
    assert result.verdict == (1, "INVALID_WORKFLOW")
    assert result.at("reason") == reason


def test_expanding_aliases_stop() -> None:
    # Each level holds ten aliases of the level before it.
    lines = ["x0: &x0 [a, a, a, a, a, a, a, a, a, a]"]
    lines += [f"x{n}: &x{n} [{', '.join([f'*x{n - 1}'] * 10)}]" for n in range(1, 30)]
    with pytest.raises(graph.source.InvalidWorkflowError, match="aliases expand"):
        _ = graph.source.read_yaml("\n".join(lines))


@pytest.mark.parametrize("head", ["on: push\n", "'on': [push]\n", "on:\n  push:\n"])
def test_on_stays_a_text_key(inline: Derive, head: str) -> None:
    assert inline(ONE, head=head).at("workflow", "triggers") == ["push"]


def test_a_file_without_triggers_is_not_a_workflow(inline: Derive) -> None:
    assert inline(ONE, head="name: CI\n").at("reason") == "NOT_A_WORKFLOW"


def test_anchors_share_values(inline: Derive) -> None:
    jobs = "  a: {runs-on: &os ubuntu, permissions: {}}\n  b: {runs-on: *os, needs: a}\n"
    second = {**record("b", 20), "started_at": "2026-12-21T00:00:12Z"}
    result = inline(jobs, record("a"), second)
    assert result.verdict == (0, "GRAPH_COMPLETE")
    assert result.at("jobs", 1, "runs_on") == "ubuntu"


@pytest.mark.parametrize(
    ("jobs", "kind", "text"),
    [
        (
            "  a: {runs-on: x, needs: '${{ fromJSON(inputs.n) }}'}\n",
            "DYNAMIC_NEEDS",
            "${{ fromJSON(inputs.n) }}",
        ),
        (
            "  a: {runs-on: x, strategy: {matrix: '${{ fromJSON(inputs.m) }}'}}\n",
            "DYNAMIC_MATRIX",
            "${{ fromJSON(inputs.m) }}",
        ),
        (
            "  a: {runs-on: x, strategy: {matrix: {v: '${{ fromJSON(inputs.m) }}'}}}\n",
            "DYNAMIC_MATRIX",
            '{"v": "${{ fromJSON(inputs.m) }}"}',
        ),
        (
            "  a: {runs-on: x, strategy: {max-parallel: 1, matrix: {v: [1, 2]}}}\n",
            "MATRIX_PARALLEL_LIMIT",
            "max-parallel: 1 for 2 cells",
        ),
        (
            "  a: {uses: ./.github/workflows/b.yml}\n",
            "CALLED_WORKFLOW",
            "./.github/workflows/b.yml",
        ),
        ("  a: {runs-on: '${{ inputs.os }}'}\n", "DYNAMIC_RUNNER", "${{ inputs.os }}"),
    ],
)
def test_unresolved_facts(inline: Derive, jobs: str, kind: str, text: str) -> None:
    result = inline(jobs)
    assert result.verdict == (1, "GRAPH_PARTIAL")
    assert result.at("unresolved") == [{"kind": kind, "job": "a", "text": text}]


def test_an_open_job_keeps_its_observations_out_of_the_model(inline: Derive) -> None:
    dynamic = "  a: {runs-on: x, strategy: {matrix: '${{ fromJSON(inputs.m) }}'}}\n"
    called = "  a: {uses: ./b.yml}\n"
    for jobs, name in ((dynamic, "a (1)"), (called, "a / inner")):
        result = inline(jobs, record(name))
        assert result.verdict == (1, "GRAPH_PARTIAL")
        assert result.at("jobs", 0, "observed_names", 0, "duration", "median_seconds") == 10
        assert result.at("critical_path") is None
        assert result.at("model", "baseline", "tasks", 0, "durationSamplesSeconds") == []
        assert "baseline.tasks[a]" in str(result.at("model_gaps"))
        with pytest.raises(model.ModelError):
            _ = model.compare_document(result.at("model"))


@pytest.mark.parametrize(
    "job",
    [
        "needs: '${{ fromJSON(inputs.n) }}'",
        "strategy: {max-parallel: 1, matrix: {v: [1, 2]}}",
    ],
)
def test_a_measured_job_with_unknown_order_gets_no_model_sample(inline: Derive, job: str) -> None:
    names = ("a (1)", "a (2)") if "matrix" in job else ("a",)
    result = inline(f"  a: {{runs-on: x, {job}}}\n", *(record(name) for name in names))
    assert result.verdict == (1, "GRAPH_PARTIAL")
    assert result.at("jobs", 0, "tasks", 0, "duration", "sample_count") == 1
    assert result.at("model", "baseline", "tasks", 0, "durationSamplesSeconds") == []


def test_a_dynamic_runner_does_not_block_the_model(inline: Derive) -> None:
    result = inline("  a: {runs-on: '${{ inputs.os }}'}\n", record("a"))
    assert result.verdict == (1, "GRAPH_PARTIAL")
    assert result.at("model_gaps") == []
    assert model.compare_document(result.at("model"))["status"] == "provisional"


def test_matrix_expansion_follows_include_and_exclude(inline: Derive) -> None:
    jobs = """\
  a:
    runs-on: ${{ matrix.os }}
    strategy:
      matrix:
        os: [linux, mac]
        v: [3.10, yes]
        exclude: [{os: mac, v: yes}]
        include:
          - {os: linux, extra: true}
          - {os: windows, v: 1}
"""
    names = ("linux, 3.1, true", "linux, yes, true", "mac, 3.1", "windows, 1")
    result = inline(jobs, *(record(f"a ({name})", 10 + n) for n, name in enumerate(names)))
    assert result.verdict == (0, "GRAPH_COMPLETE")
    assert [result.at("jobs", 0, "tasks", n, "matrix") for n in range(4)] == [
        {"os": "linux", "v": 3.1, "extra": True},
        {"os": "linux", "v": "yes", "extra": True},
        {"os": "mac", "v": 3.1},
        {"os": "windows", "v": 1},
    ]
    assert result.at("jobs", 0, "tasks", 3, "runs_on") == "windows"


UNNAMED = "on: push\njobs: {a: {runs-on: x}}\n"


@pytest.mark.parametrize(
    ("folder", "observed", "expected"),
    [
        (".github/workflows", ".github/workflows/ci.yml", (0, "GRAPH_COMPLETE")),
        (".github/workflows", ".github/workflows/other.yml", (2, "UNMATCHED_RUN")),
        (".github/workflows", "Deploy", (2, "UNMATCHED_RUN")),
        ("copy", "Deploy", (2, "UNMATCHED_RUN")),
        ("copy", ".github/workflows/ci.yml", (1, "GRAPH_PARTIAL")),
        ("copy", None, (1, "GRAPH_PARTIAL")),
    ],
)
def test_an_unnamed_workflow_takes_the_name_of_its_path(
    tmp_path: Path, folder: str, observed: str | None, expected: tuple[int, str]
) -> None:
    workflow, jobs = tmp_path / folder / "ci.yml", tmp_path / "jobs.json"
    workflow.parent.mkdir(parents=True)
    _ = workflow.write_text(UNNAMED)
    page = {"total_count": 1, "jobs": [record("a", workflow_name=observed)]}
    _ = jobs.write_text(json.dumps(page))
    result = derive(workflow, jobs)
    assert result.verdict == expected
    if expected[1] == "GRAPH_PARTIAL":
        assert result.at("unresolved", 0, "kind") == "RUN_IDENTITY"


def test_a_named_workflow_needs_a_named_run(inline: Derive) -> None:
    result = inline(ONE, record("a", workflow_name=None))
    assert result.verdict == (1, "GRAPH_PARTIAL")
    assert result.at("unresolved", 0, "kind") == "RUN_IDENTITY"


def test_job_concurrency_leaves_the_order_open(inline: Derive) -> None:
    later = {"started_at": "2026-12-21T00:00:40Z", "completed_at": "2026-12-21T00:00:50Z"}
    records = (record("a"), {**record("b"), **later})
    grouped = "  a: {runs-on: x, concurrency: g}\n  b: {runs-on: x, concurrency: {group: g}}\n"
    result = inline(grouped, *records)
    assert result.verdict == (1, "GRAPH_PARTIAL")
    assert result.at("unresolved") == [
        {"kind": "JOB_CONCURRENCY", "job": "a", "text": "g"},
        {"kind": "JOB_CONCURRENCY", "job": "b", "text": '{"group": "g"}'},
    ]
    assert result.at("critical_path") is None
    # The same times without a group are legal, because b can wait for a runner.
    free = inline("  a: {runs-on: x}\n  b: {runs-on: x}\n", *records)
    assert free.verdict == (0, "GRAPH_COMPLETE")
    assert free.at("runs", 0, "longest_wait") == {"name": "b", "seconds": 40}


@pytest.mark.parametrize(("start", "code"), [("09", 2), ("10", 0)])
def test_a_job_that_starts_before_its_need_ends(inline: Derive, start: str, code: int) -> None:
    second = {**record("b", 20), "started_at": f"2026-12-21T00:00:{start}Z"}
    result = inline("  a: {runs-on: x}\n  b: {runs-on: x, needs: a}\n", record("a"), second)
    assert result.code == code
    if code:
        assert result.at("reason") == "NEEDS_ORDER"
        assert result.at("observed_names") == ["b"]


def test_one_attempt_cannot_hold_a_task_twice(inline: Derive) -> None:
    result = inline(ONE, record("a"), {**record("a", 20), "id": 5})
    assert result.verdict == (2, "UNMATCHED_RUN")
    assert result.at("reason") == "REPEATED_JOB"


def test_a_missing_cell_is_unmeasured(inline: Derive) -> None:
    jobs = "  a: {runs-on: x, strategy: {matrix: {v: [1, 2]}}}\n"
    result = inline(jobs, record("a (1)"))
    assert result.verdict == (1, "GRAPH_UNMEASURED")
    assert result.at("unmeasured") == ["a/2"]
    assert result.at("runs", 0, "workflow_duration_excluded") == "JOB_NOT_OBSERVED"


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"completed_at": "2026-12-21T00:00:00Z"}, "NO_POSITIVE_INTERVAL"),
        ({"status": "in_progress", "conclusion": None, "completed_at": None}, "NOT_COMPLETED"),
        ({"conclusion": "failure"}, "NOT_SUCCESSFUL"),
    ],
)
def test_excluded_samples(inline: Derive, changes: dict[str, object], reason: str) -> None:
    result = inline(ONE, {**record("a"), **changes})
    assert result.verdict == (1, "GRAPH_UNMEASURED")
    assert result.at("jobs", 0, "tasks", 0, "excluded") == {reason: 1}


def test_a_rerun_measures_the_job_but_not_the_workflow(inline: Derive) -> None:
    result = inline(ONE, record("a", run_attempt=2))
    assert result.verdict == (1, "GRAPH_UNMEASURED")
    assert result.at("unmeasured") == []
    assert result.at("critical_path", "seconds") == 10
    assert result.at("model_gaps") == [
        "baseline.observedWorkflowDurationSamplesSeconds",
        "candidate",
    ]


def test_a_repeated_capture_counts_once() -> None:
    result = fixture(*VALIDATE, VALIDATE[1])
    assert result.at("jobs", 0, "tasks", 0, "duration", "sample_count") == 2


PAGE: str = json.dumps({"total_count": 1, "jobs": [record("a")]})
HALF: str = json.dumps({"total_count": 2, "jobs": [record("a")]})

MIXED: str = json.dumps(
    {"total_count": 2, "jobs": [record("a"), {**record("b"), "head_sha": "b" * 40}]}
)


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"\xff", "NOT_UTF8"),
        (b"{", "NOT_JSON"),
        (b"", "NO_JOBS"),
        (b'{"total_count": 0, "jobs": []}', "NO_JOBS"),
        (b'{"jobs": [{"name": "a", "startedAt": "2026-12-21T00:00:00Z"}]}', "NOT_JOBS_RESPONSE"),
        (PAGE.replace("2026-12-21T00:00:00Z", "soon").encode(), "NOT_JOBS_RESPONSE"),
        (PAGE.replace("00:00:00Z", "00:00:00").encode(), "NOT_JOBS_RESPONSE"),
        (HALF.encode(), "TRUNCATED"),
        (PAGE.replace('"id"', '"name": "b", "id"').encode(), "DUPLICATE_KEY"),
        (PAGE.replace('"total_count": 1', '"total_count": 0').encode(), "INCONSISTENT"),
        (MIXED.encode(), "INCONSISTENT"),
    ],
)
def test_unusable_jobs_file(tmp_path: Path, content: bytes, reason: str) -> None:
    jobs = tmp_path / "jobs.json"
    _ = jobs.write_bytes(content)
    result = derive(FIXTURES / "validate-source.yml", jobs)
    assert result.verdict == (2, "UNUSABLE_INPUT")
    assert (result.at("path"), result.at("reason")) == (str(jobs), reason)


@pytest.mark.parametrize("join", ["{}\n{}", "[{},{}]"])
def test_pages_join(tmp_path: Path, join: str) -> None:
    pages = [json.dumps({"total_count": 2, "jobs": [record(name)]}) for name in ("a", "b")]
    jobs, workflow = tmp_path / "jobs.json", tmp_path / "w.yml"
    _ = jobs.write_text(join.replace("{}", "%s") % tuple(pages))
    _ = workflow.write_text("name: CI\non: push\njobs: {a: {runs-on: x}, b: {runs-on: x}}\n")
    assert derive(workflow, jobs).verdict == (0, "GRAPH_COMPLETE")


def test_missing_workflow(tmp_path: Path) -> None:
    result = derive(tmp_path / "none.yml")
    assert result.verdict == (2, "UNUSABLE_INPUT")
    assert result.at("reason") == "MISSING"
    assert derive(tmp_path).at("reason") == "UNREADABLE"
