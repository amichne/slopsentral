#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["pyyaml==6.0.3"]
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Derive the graph of one workflow from its YAML and from saved run records.

The output holds the declared facts, the measured durations, and a model for
ci_workflow_model.py. This command does not establish:
- that a run used this version of the file (compare `runs[].head_sha`);
- which jobs an `if` condition selects, because the model schedules every job;
- the cause of a wait: `runs[].longest_wait` includes the queue time of the runner;
- runner capacity or the inside of a called workflow;
- artifacts that a script or a composite action transfers;
- that a job proves a behavior. The output IDs in the model name jobs and uploads only.
"""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Final, assert_never

import ci_workflow_model as model
import workflow_runs as runs
import workflow_source as source
from workflow_source import JsonValue

SCHEMA_VERSION: Final = 1
GATE_DEPENDENTS: Final = 2
WORKFLOW_FOLDER: Final = ".github/workflows/"
LONG_NAME: Final = 100
NAME_LIST_LIMIT: Final = 20


class Outcome(StrEnum):
    GRAPH_COMPLETE = "GRAPH_COMPLETE"
    GRAPH_UNMEASURED = "GRAPH_UNMEASURED"
    GRAPH_PARTIAL = "GRAPH_PARTIAL"
    INVALID_WORKFLOW = "INVALID_WORKFLOW"
    UNMATCHED_RUN = "UNMATCHED_RUN"
    UNUSABLE_INPUT = "UNUSABLE_INPUT"


def exit_code(outcome: Outcome) -> int:
    match outcome:
        case Outcome.GRAPH_COMPLETE:
            return 0
        case Outcome.GRAPH_UNMEASURED | Outcome.GRAPH_PARTIAL | Outcome.INVALID_WORKFLOW:
            return 1
        case Outcome.UNMATCHED_RUN | Outcome.UNUSABLE_INPUT:
            return 2
        case _ as unreachable:
            assert_never(unreachable)


class Gap(StrEnum):
    """A fact that the inputs do not settle."""

    DYNAMIC_NEEDS = "DYNAMIC_NEEDS"
    DYNAMIC_MATRIX = "DYNAMIC_MATRIX"
    MATRIX_PARALLEL_LIMIT = "MATRIX_PARALLEL_LIMIT"
    CALLED_WORKFLOW = "CALLED_WORKFLOW"
    JOB_CONCURRENCY = "JOB_CONCURRENCY"
    DYNAMIC_RUNNER = "DYNAMIC_RUNNER"
    RUN_IDENTITY = "RUN_IDENTITY"


def changes_graph(gap: Gap) -> bool:
    match gap:
        case (
            Gap.DYNAMIC_NEEDS
            | Gap.DYNAMIC_MATRIX
            | Gap.MATRIX_PARALLEL_LIMIT
            | Gap.CALLED_WORKFLOW
            | Gap.JOB_CONCURRENCY
        ):
            return True
        case Gap.DYNAMIC_RUNNER | Gap.RUN_IDENTITY:
            return False
        case _ as unreachable:
            assert_never(unreachable)


class Mismatch(StrEnum):
    WORKFLOW_NAME = "WORKFLOW_NAME"
    UNKNOWN_JOB = "UNKNOWN_JOB"
    AMBIGUOUS_JOB = "AMBIGUOUS_JOB"
    REPEATED_JOB = "REPEATED_JOB"
    NEEDS_ORDER = "NEEDS_ORDER"


class RunExclusion(StrEnum):
    """The reason that a run gives no duration for the whole workflow."""

    RERUN = "RERUN"
    JOB_WITHOUT_DURATION = "JOB_WITHOUT_DURATION"
    JOB_NOT_OBSERVED = "JOB_NOT_OBSERVED"


class UnmatchedRunError(Exception):
    """A run record does not belong to this workflow text."""

    def __init__(
        self, run_id: int, reason: Mismatch, observed: Sequence[str], declared: Sequence[str]
    ) -> None:
        super().__init__(reason)
        self.run_id: int = run_id
        self.reason: Mismatch = reason
        self.observed: tuple[str, ...] = tuple(observed)
        self.declared: tuple[str, ...] = tuple(declared)


@dataclass(frozen=True, slots=True)
class Unresolved:
    gap: Gap
    job: str | None
    text: str


@dataclass(slots=True)
class Tally:
    samples: list[float] = field(default_factory=list)
    excluded: Counter[runs.Exclusion] = field(default_factory=Counter)

    def add(self, timing: runs.Interval | runs.Exclusion) -> None:
        match timing:
            case runs.Interval():
                self.samples.append(timing.seconds)
            case runs.Exclusion():
                self.excluded[timing] += 1
            case _ as unreachable:
                assert_never(unreachable)


@dataclass(frozen=True, slots=True)
class Execution:
    """One task of the model: a job, one matrix cell, or a placeholder for unknown cells."""

    task_id: str
    job: source.Job
    labels: tuple[str, ...]
    runs_on: JsonValue
    cell: source.Cell | None


@dataclass(frozen=True, slots=True)
class Graph:
    workflow: source.Workflow
    executions: tuple[Execution, ...]
    unresolved: tuple[Unresolved, ...]

    @property
    def open_jobs(self) -> frozenset[str]:
        return frozenset(
            item.job for item in self.unresolved if item.job is not None and changes_graph(item.gap)
        )


@dataclass(frozen=True, slots=True)
class Wait:
    """The time between the end of the last need of a job and the start of the job."""

    name: str
    seconds: float


@dataclass(slots=True)
class Measurements:
    tasks: dict[str, Tally]
    names: dict[str, dict[str, Tally]]
    workflow: list[float] = field(default_factory=list)
    excluded_runs: dict[int, RunExclusion] = field(default_factory=dict)
    waits: dict[int, Wait | None] = field(default_factory=dict)
    unresolved: list[Unresolved] = field(default_factory=list)


def _matrix_gaps(job: source.Job) -> list[Unresolved]:
    match job.matrix:
        case source.NoMatrix():
            return []
        case source.Dynamic(text):
            return [Unresolved(Gap.DYNAMIC_MATRIX, job.key, text)]
        case source.LiteralMatrix(cells, limit):
            if limit is None or (isinstance(limit, int) and limit >= len(cells)):
                return []
            text = f"max-parallel: {source.text_of(limit)} for {len(cells)} cells"
            return [Unresolved(Gap.MATRIX_PARALLEL_LIMIT, job.key, text)]
        case _ as unreachable:
            assert_never(unreachable)


def _gaps(job: source.Job, executions: Iterable[Execution]) -> list[Unresolved]:
    gaps = _matrix_gaps(job)
    if isinstance(job.needs, source.Dynamic):
        gaps.append(Unresolved(Gap.DYNAMIC_NEEDS, job.key, job.needs.text))
    if job.concurrency is not None:
        # A shared group runs jobs one at a time in an order that the file does not give.
        text = source.text_of(job.concurrency)
        gaps.append(Unresolved(Gap.JOB_CONCURRENCY, job.key, text))
    match job.work:
        case source.CalledWorkflow(uses):
            gaps.append(Unresolved(Gap.CALLED_WORKFLOW, job.key, uses))
        case source.RunnerJob():
            dynamic = {
                source.text_of(item.runs_on)
                for item in executions
                if source.has_expression(item.runs_on)
            }
            gaps.extend(Unresolved(Gap.DYNAMIC_RUNNER, job.key, text) for text in sorted(dynamic))
        case _ as unreachable:
            assert_never(unreachable)
    return gaps


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", text.lower()).strip("-")


def _cell_labels(job: source.Job, cell: source.Cell) -> tuple[str, ...]:
    """Return the names that GitHub can show for one cell."""
    rendered = source.text_of(source.apply_cell(job.name, cell))
    if rendered != job.name:
        return (rendered,)
    # An expression that this command does not evaluate can also hide the cell.
    unknown = (rendered,) if source.has_expression(rendered) else ()
    every = ", ".join(source.leaves(dict(cell.values)))
    declared = ", ".join(source.leaves([cell.values[key] for key in cell.declared_keys]))
    return tuple(dict.fromkeys((*unknown, f"{rendered} ({every})", f"{rendered} ({declared})")))


def _executions(job: source.Job) -> list[Execution]:
    runs_on = job.work.runs_on if isinstance(job.work, source.RunnerJob) else None
    match job.matrix:
        case source.NoMatrix() | source.Dynamic():
            return [Execution(job.key, job, (job.name,), runs_on, None)]
        case source.LiteralMatrix(cells):
            slugs = [_slug("-".join(source.leaves(dict(cell.values)))) for cell in cells]
            counts = Counter(slugs)
            return [
                Execution(
                    f"{job.key}/{slug}"
                    if slug and counts[slug] == 1
                    else f"{job.key}/{slug}:{index}",
                    job,
                    _cell_labels(job, cell),
                    source.apply_cell(runs_on, cell),
                    cell,
                )
                for index, (slug, cell) in enumerate(zip(slugs, cells, strict=True), start=1)
            ]
        case _ as unreachable:
            assert_never(unreachable)


def build_graph(workflow: source.Workflow) -> Graph:
    executions: list[Execution] = []
    unresolved: list[Unresolved] = []
    for job in workflow.jobs:
        expanded = _executions(job)
        executions.extend(expanded)
        unresolved.extend(_gaps(job, expanded))
    return Graph(workflow, tuple(executions), tuple(unresolved))


@dataclass(frozen=True, slots=True)
class TaskTarget:
    job: str
    task_id: str


@dataclass(frozen=True, slots=True)
class JobTarget:
    """The name belongs to the job, but no single task of the model owns it."""

    job: str


type Target = TaskTarget | JobTarget


def _pattern(label: str, suffix: str = "") -> re.Pattern[str]:
    literal = (re.escape(part) for part in source.EXPRESSION.split(label))
    return re.compile(".+".join(literal) + suffix, re.DOTALL)


def _single_task(job: source.Job) -> bool:
    return isinstance(job.work, source.RunnerJob) and not isinstance(job.matrix, source.Dynamic)


def _job_suffix(job: source.Job, labels: Iterable[str]) -> str | None:
    """Return the suffix of names that belong to the job but to no single task."""
    match job.matrix:
        case source.NoMatrix():
            cells = ""
        case source.Dynamic():
            cells = r"(?: \(.+\))?"
        case source.LiteralMatrix(values):
            nested = any(
                source.leaves(value) != [source.text_of(value)]
                for cell in values
                for value in cell.values.values()
            )
            uncertain = nested or any(len(label) > LONG_NAME for label in labels)
            cells = r" \(.+" if uncertain else ""
        case _ as unreachable:
            assert_never(unreachable)
    match job.work:
        case source.CalledWorkflow():
            return cells + r"(?: / .+)?"
        case source.RunnerJob():
            return cells or None
        case _ as unreachable:
            assert_never(unreachable)


class Matcher:
    """Map the name of an observed job to its task. The most exact rule wins."""

    def __init__(self, graph: Graph) -> None:
        by_job: dict[str, list[Execution]] = {}
        for execution in graph.executions:
            by_job.setdefault(execution.job.key, []).append(execution)
        tasks: list[tuple[re.Pattern[str], Target]] = []
        exact: list[tuple[re.Pattern[str], Target]] = []
        templates: list[tuple[re.Pattern[str], Target]] = []
        jobs: list[tuple[re.Pattern[str], Target]] = []
        for job in graph.workflow.jobs:
            whole = JobTarget(job.key)
            # GitHub shows the raw name when it skips a job before it expands the matrix.
            templates.append((re.compile(re.escape(job.name)), whole))
            labels = [label for item in by_job[job.key] for label in item.labels]
            suffix = _job_suffix(job, labels)
            if suffix is not None:
                roots = (
                    [job.name] if isinstance(job.matrix, source.Dynamic) else [*labels, job.name]
                )
                jobs.extend((_pattern(root, suffix), whole) for root in roots)
            if _single_task(job):
                for item in by_job[job.key]:
                    for label in item.labels:
                        rule = (_pattern(label), TaskTarget(item.job.key, item.task_id))
                        (tasks if source.has_expression(label) else exact).append(rule)
        self._tiers: tuple[list[tuple[re.Pattern[str], Target]], ...] = (
            exact,
            templates,
            tasks,
            jobs,
        )

    def find(self, name: str) -> Target | Mismatch:
        for tier in self._tiers:
            found = {target for pattern, target in tier if pattern.fullmatch(name)}
            jobs = {target.job for target in found}
            if len(jobs) > 1:
                return Mismatch.AMBIGUOUS_JOB
            if len(found) > 1:
                return JobTarget(jobs.pop())
            if found:
                return found.pop()
        return Mismatch.UNKNOWN_JOB


def _located_name(path: Path) -> str | None:
    """Return the path in the repository, which GitHub shows for a workflow without a name."""
    resolved = path.resolve()
    folder = resolved.parent
    if (folder.parent.name, folder.name) == (".github", "workflows"):
        return f"{WORKFLOW_FOLDER}{resolved.name}"
    return None


def _check_identity(workflow: source.Workflow, path: Path, run: runs.Run) -> Unresolved | None:
    """Reject a run of another workflow. Return a gap when the names cannot settle it."""
    expected = workflow.name or _located_name(path)
    names = {job.workflow_name for job in run.jobs if job.workflow_name is not None}
    foreign = (
        {name for name in names if not name.startswith(WORKFLOW_FOLDER)}
        if expected is None
        else names - {expected}
    )
    if foreign or len(names) > 1:
        declared = [expected or f"{WORKFLOW_FOLDER}*"]
        raise UnmatchedRunError(run.run_id, Mismatch.WORKFLOW_NAME, sorted(names), declared)
    if expected is not None and all(job.workflow_name is not None for job in run.jobs):
        return None
    observed = ", ".join(sorted(names)) or "no workflow name"
    declared_name = expected or "a workflow without a name, outside .github/workflows"
    text = f"run {run.run_id} has {observed}; the file is {declared_name}"
    return Unresolved(Gap.RUN_IDENTITY, None, text)


type Matched = Sequence[tuple[Target, runs.ObservedJob]]


def _match_run(graph: Graph, matcher: Matcher, run: runs.Run) -> Matched:
    matched: list[tuple[Target, runs.ObservedJob]] = []
    failed: dict[Mismatch, list[str]] = {}
    for job in run.jobs:
        target = matcher.find(job.name)
        if isinstance(target, Mismatch):
            failed.setdefault(target, []).append(job.name)
        else:
            matched.append((target, job))
    for reason in (Mismatch.UNKNOWN_JOB, Mismatch.AMBIGUOUS_JOB):
        if reason in failed:
            declared = [job.name for job in graph.workflow.jobs]
            raise UnmatchedRunError(run.run_id, reason, sorted(set(failed[reason])), declared)
    seen = Counter((target, job.attempt) for target, job in matched)
    repeated = {
        job.name
        for target, job in matched
        if isinstance(target, TaskTarget) and seen[target, job.attempt] > 1
    }
    if repeated:
        declared = [job.name for job in graph.workflow.jobs]
        raise UnmatchedRunError(run.run_id, Mismatch.REPEATED_JOB, sorted(repeated), declared)
    return matched


def _longest_wait(graph: Graph, run_id: int, matched: Matched) -> Wait | None:
    """Compare a full first attempt with the declared needs.

    A job that starts before its need ends contradicts the file. A late start does not,
    because the records do not separate a wait for a runner from another cause.
    """
    jobs = {job.key: job for job in graph.workflow.jobs}
    timed = [
        (target.job, observed.name, observed.timing)
        for target, observed in matched
        if isinstance(observed.timing, runs.Interval)
    ]
    first = min(timing.started for _, _, timing in timed)
    ends = {
        key: max(timing.completed for owner, _, timing in timed if owner == key)
        for key in {owner for owner, _, _ in timed}
    }
    waits: list[Wait] = []
    for key, name, timing in timed:
        job = jobs[key]
        # The jobs inside a called workflow can have needs that this file does not show.
        if isinstance(job.needs, source.Dynamic) or isinstance(job.work, source.CalledWorkflow):
            continue
        ready = max((ends[need] for need in job.needs.jobs), default=first)
        wait = Wait(name, (timing.started - ready).total_seconds())
        if wait.seconds < 0:
            needs = [jobs[need].name for need in job.needs.jobs]
            raise UnmatchedRunError(run_id, Mismatch.NEEDS_ORDER, [name], needs)
        waits.append(wait)
    return max(waits, key=lambda wait: wait.seconds, default=None)


def _workflow_seconds(graph: Graph, matched: Matched) -> float | RunExclusion:
    """Return the time from the first job start to the last job end of a full, first attempt."""
    if any(job.attempt > 1 for _, job in matched):
        return RunExclusion.RERUN
    intervals = [job.timing for _, job in matched if isinstance(job.timing, runs.Interval)]
    if len(intervals) != len(matched):
        return RunExclusion.JOB_WITHOUT_DURATION
    seen = {target for target, _ in matched}
    if any(
        TaskTarget(item.job.key, item.task_id) not in seen and JobTarget(item.job.key) not in seen
        for item in graph.executions
    ):
        return RunExclusion.JOB_NOT_OBSERVED
    return (
        max(item.completed for item in intervals) - min(item.started for item in intervals)
    ).total_seconds()


def measure(graph: Graph, path: Path, observed: Sequence[runs.Run]) -> Measurements:
    matcher = Matcher(graph)
    result = Measurements({item.task_id: Tally() for item in graph.executions}, {})
    for run in observed:
        gap = _check_identity(graph.workflow, path, run)
        if gap is not None:
            result.unresolved.append(gap)
        matched = _match_run(graph, matcher, run)
        for target, job in matched:
            match target:
                case TaskTarget(_, task_id):
                    result.tasks[task_id].add(job.timing)
                case JobTarget(key):
                    names = result.names.setdefault(key, {})
                    names.setdefault(job.name, Tally()).add(job.timing)
                case _ as unreachable:
                    assert_never(unreachable)
        seconds = _workflow_seconds(graph, matched)
        match seconds:
            case RunExclusion():
                result.excluded_runs[run.run_id] = seconds
            case float():
                result.workflow.append(seconds)
                result.waits[run.run_id] = _longest_wait(graph, run.run_id, matched)
            case _ as unreachable:
                assert_never(unreachable)
    return result


def _outputs(graph: Graph) -> dict[str, tuple[str, ...]]:
    """Name the job check and each upload. The model needs one owner for each output."""
    uploads: dict[str, tuple[str, ...]] = {}
    for item in graph.executions:
        rendered = (
            upload.name
            if item.cell is None
            else source.text_of(source.apply_cell(upload.name, item.cell))
            for upload in item.job.uploads
        )
        uploads[item.task_id] = tuple(dict.fromkeys(_slug(name) for name in rendered))
    owners = Counter(slug for slugs in uploads.values() for slug in slugs)
    return {
        task_id: (
            f"check:{task_id}",
            *(
                f"artifact:{slug}" if owners[slug] == 1 else f"artifact:{task_id}/{slug}"
                for slug in slugs
            ),
        )
        for task_id, slugs in uploads.items()
    }


def _plan(graph: Graph, measured: Measurements) -> model.Plan:
    """Build the plan. A task with an open fact gets no sample, so the checker rejects it."""
    by_job: dict[str, list[str]] = {}
    for item in graph.executions:
        by_job.setdefault(item.job.key, []).append(item.task_id)
    outputs = _outputs(graph)
    tasks: dict[str, model.Task] = {}
    for item in graph.executions:
        needs = item.job.needs.jobs if isinstance(item.job.needs, source.StaticNeeds) else ()
        samples = measured.tasks[item.task_id].samples
        tasks[item.task_id] = model.Task(
            id=item.task_id,
            needs=tuple(task_id for need in needs for task_id in by_job[need]),
            outputs=outputs[item.task_id],
            duration_samples_seconds=() if item.job.key in graph.open_jobs else tuple(samples),
            execution_class="artifact-consumer" if item.job.downloads else "other",
        )
    dependents = Counter(need for task in tasks.values() for need in task.needs)
    gates = tuple(key for key in tasks if dependents[key] >= GATE_DEPENDENTS)
    roots = tuple(key for key, task in tasks.items() if not task.needs)
    return model.Plan(tasks, gates or roots, tuple(measured.workflow))


def _plan_document(plan: model.Plan) -> dict[str, object]:
    return {
        "tasks": [
            {
                "id": task.id,
                "needs": list(task.needs),
                "outputs": list(task.outputs),
                "durationSamplesSeconds": list(task.duration_samples_seconds),
                "executionClass": task.execution_class,
            }
            for task in plan.tasks.values()
        ],
        "fanoutGateTaskIds": list(plan.fanout_gate_task_ids),
        "observedWorkflowDurationSamplesSeconds": list(
            plan.observed_workflow_duration_samples_seconds
        ),
    }


def _stats(samples: Sequence[float]) -> dict[str, object] | None:
    if not samples:
        return None
    stats = model.duration_stats(samples)
    return {
        "sample_count": stats.count,
        "median_seconds": stats.median_seconds,
        "minimum_seconds": stats.minimum_seconds,
        "maximum_seconds": stats.maximum_seconds,
    }


def _tally_document(tally: Tally) -> dict[str, object]:
    return {
        "duration": _stats(tally.samples),
        "excluded": {reason.value: count for reason, count in sorted(tally.excluded.items())},
    }


def _provenance(observed: Sequence[runs.Run]) -> dict[str, object] | None:
    completed = [
        job.timing.completed
        for run in observed
        for job in run.jobs
        if isinstance(job.timing, runs.Interval)
    ]
    if not completed:
        return None
    run_ids = [run.run_id for run in observed]
    return {
        "description": "Derived by workflow_graph.py from the workflow file and its run records",
        "observedAt": max(completed).date().isoformat(),
        "source": "GitHub Actions jobs endpoint",
        "baselineRunIds": run_ids,
        "candidateRunIds": run_ids,
    }


def _model_document(
    plan: model.Plan,
    schedule: model.Schedule | None,
    provenance: Mapping[str, object] | None,
    *,
    ready: bool,
) -> dict[str, object]:
    """Compare the plan with itself. The reader replaces the candidate and sets the budgets."""
    gate = (
        None
        if schedule is None
        else max(schedule.finishes[task_id] for task_id in plan.fanout_gate_task_ids)
    )
    document: dict[str, object] = {
        "schemaVersion": model.SCHEMA_VERSION,
        "baseline": _plan_document(plan),
        "candidate": _plan_document(plan) if ready else None,
        "expectations": {
            "outputEquivalence": "exact",
            "timingEvidenceMode": "provisional",
            "minimumCriticalPathReductionSeconds": 0,
            "maximumCandidateCriticalPathSeconds": (
                None if schedule is None else schedule.critical_path_seconds
            ),
            "minimumFanoutGateReductionSeconds": 0,
            "maximumCandidateFanoutGateSeconds": gate,
            "maximumCandidateTaskCountIncrease": 0,
            "maximumMedianModelDriftRatio": 1,
            "minimumTaskSamples": model.RECOMMENDED_SAMPLE_FLOOR,
            "minimumWorkflowSamples": model.RECOMMENDED_SAMPLE_FLOOR,
        },
    }
    if provenance is not None:
        document["provenance"] = provenance
    return document


def _model_gaps(graph: Graph, plan: model.Plan, schedule: model.Schedule | None) -> list[str]:
    """List each place in the model that the reader must fill before the checker accepts it."""
    gaps: list[str] = []
    for item in graph.unresolved:
        match item.gap:
            case Gap.DYNAMIC_NEEDS | Gap.JOB_CONCURRENCY:
                gaps.append(f"baseline.tasks[{item.job}].needs")
            case Gap.DYNAMIC_MATRIX | Gap.CALLED_WORKFLOW:
                gaps.append(f"baseline.tasks[{item.job}]")
            case Gap.MATRIX_PARALLEL_LIMIT:
                gaps.append(f"baseline.tasks[{item.job}/*].needs")
            case Gap.DYNAMIC_RUNNER | Gap.RUN_IDENTITY:
                pass
            case _ as unreachable:
                assert_never(unreachable)
    gaps.extend(
        f"baseline.tasks[{task.id}].durationSamplesSeconds"
        for task in plan.tasks.values()
        if not task.duration_samples_seconds
    )
    if not plan.observed_workflow_duration_samples_seconds:
        gaps.append("baseline.observedWorkflowDurationSamplesSeconds")
    if schedule is None:
        gaps.append("expectations.maximumCandidateCriticalPathSeconds")
        gaps.append("expectations.maximumCandidateFanoutGateSeconds")
    if gaps:
        gaps.append("candidate")
    return gaps


def _job_document(graph: Graph, measured: Measurements, job: source.Job) -> dict[str, object]:
    match job.needs:
        case source.StaticNeeds(needed):
            needs: list[str] | None = list(needed)
        case source.Dynamic():
            needs = None
        case _ as unreachable:
            assert_never(unreachable)
    match job.work:
        case source.CalledWorkflow(uses):
            work: dict[str, object] = {"uses": uses}
        case source.RunnerJob(runs_on):
            work = {"runs_on": runs_on}
        case _ as unreachable:
            assert_never(unreachable)
    match job.matrix:
        case source.NoMatrix():
            size: dict[str, object] = {}
        case source.LiteralMatrix(cells):
            size = {"matrix_size": len(cells)}
        case source.Dynamic():
            size = {"matrix_size": None}
        case _ as unreachable:
            assert_never(unreachable)
    return {
        "id": job.declared_id,
        "name": job.name,
        "needs": needs,
        **work,
        **size,
        "if": job.condition,
        "timeout_minutes": job.timeout_minutes,
        "permissions": job.permissions,
        "concurrency": job.concurrency,
        "uploads": [item.name for item in job.uploads],
        "downloads": [
            {
                "name": item.name,
                "pattern": item.pattern,
                "artifact_ids": item.artifact_ids,
                "run_id": item.run_id,
            }
            for item in job.downloads
        ],
        "tasks": [
            {
                "id": item.task_id,
                "runs_on": item.runs_on,
                "matrix": None if item.cell is None else dict(item.cell.values),
                **_tally_document(measured.tasks[item.task_id]),
            }
            for item in graph.executions
            if item.job.key == job.key
        ],
        "observed_names": [
            {"name": name, **_tally_document(tally)}
            for name, tally in sorted(measured.names.get(job.key, {}).items())
        ],
    }


def _wait_document(wait: Wait | None) -> dict[str, object] | None:
    return None if wait is None else {"name": wait.name, "seconds": wait.seconds}


def _critical_path(plan: model.Plan, schedule: model.Schedule) -> dict[str, object]:
    return {
        "task_ids": list(schedule.critical_path_task_ids),
        "seconds": schedule.critical_path_seconds,
        "slack_seconds": model.slack_seconds(plan, schedule),
    }


def describe(
    workflow: source.Workflow, path: Path, digest: str, observed: Sequence[runs.Run]
) -> tuple[Outcome, dict[str, object]]:
    graph = build_graph(workflow)
    measured = measure(graph, path, observed)
    unresolved = (*graph.unresolved, *measured.unresolved)
    plan = _plan(graph, measured)
    unmeasured = [
        item.task_id
        for item in graph.executions
        if item.job.key not in graph.open_jobs and not measured.tasks[item.task_id].samples
    ]
    timed = not graph.open_jobs and not unmeasured
    schedule = model.schedule_plan(plan) if timed else None
    if unresolved:
        outcome = Outcome.GRAPH_PARTIAL
    elif unmeasured or not measured.workflow:
        outcome = Outcome.GRAPH_UNMEASURED
    else:
        outcome = Outcome.GRAPH_COMPLETE
    gaps = _model_gaps(graph, plan, schedule)
    return outcome, {
        "workflow": {
            "name": workflow.name,
            "sha256": digest,
            "triggers": list(workflow.triggers),
            "permissions": workflow.permissions,
            "concurrency": workflow.concurrency,
        },
        "unresolved": [
            {"kind": item.gap.value, "job": item.job, "text": item.text} for item in unresolved
        ],
        "unmeasured": unmeasured,
        "critical_path": None if schedule is None else _critical_path(plan, schedule),
        "workflow_duration": _stats(measured.workflow),
        "runs": [
            {
                "run_id": run.run_id,
                "head_sha": run.head_sha,
                "workflow_duration_excluded": measured.excluded_runs.get(run.run_id),
                "longest_wait": _wait_document(measured.waits.get(run.run_id)),
            }
            for run in observed
        ],
        "jobs": [_job_document(graph, measured, job) for job in workflow.jobs],
        "model_gaps": gaps,
        "model": _model_document(plan, schedule, _provenance(observed), ready=not gaps),
    }


def examine(workflow: Path, jobs: Sequence[Path]) -> tuple[Outcome, dict[str, object]]:
    try:
        text = runs.read_text(workflow)
        parsed = source.parse_workflow(text)
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return describe(parsed, workflow, digest, runs.read_runs(jobs))
    except source.InvalidWorkflowError as error:
        return Outcome.INVALID_WORKFLOW, {"reason": error.reason.value, "detail": error.detail}
    except UnmatchedRunError as error:
        return Outcome.UNMATCHED_RUN, {
            "run_id": error.run_id,
            "reason": error.reason.value,
            "observed_names": list(error.observed[:NAME_LIST_LIMIT]),
            "declared_names": list(error.declared[:NAME_LIST_LIMIT]),
        }
    except runs.UnusableInputError as error:
        return Outcome.UNUSABLE_INPUT, {
            "path": str(error.path),
            "reason": error.problem.value,
            "detail": error.detail,
        }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    _ = parser.add_argument("--workflow", type=Path, required=True, help="workflow YAML file")
    _ = parser.add_argument(
        "--jobs",
        type=Path,
        nargs="+",
        action="extend",
        default=[],
        help="saved JSON of `gh api repos/O/R/actions/runs/ID/jobs?per_page=100`",
    )
    options = parser.parse_args(argv)
    workflow: Path = options.workflow
    jobs: list[Path] = options.jobs
    outcome, evidence = examine(workflow, jobs)
    document = {"schema_version": SCHEMA_VERSION, "type": outcome.value, **evidence}
    print(json.dumps(document, indent=2, allow_nan=False))
    return exit_code(outcome)


if __name__ == "__main__":
    sys.exit(main())
