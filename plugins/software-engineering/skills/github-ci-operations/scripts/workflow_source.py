# ruff: noqa: INP001 -- a script in this directory imports this module by its path
"""Parse one GitHub Actions workflow file into the facts that it declares.

The scalars follow the YAML 1.2 core rules, so `on`, `yes`, and `3:30` stay text.
The parser does not evaluate an expression. A dynamic `needs` or matrix has its own type.
"""

import graphlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final, assert_never

import yaml

type JsonValue = None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]

EXPRESSION: Final = re.compile(r"\$\{\{.*?\}\}", re.DOTALL)
MATRIX_PROPERTY: Final = re.compile(r"\$\{\{\s*matrix((?:\.[A-Za-z_][\w-]*)+)\s*\}\}")
JOB_ID: Final = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
INTEGER: Final = re.compile(r"[-+]?[0-9]{1,18}")
FLOAT: Final = re.compile(r"[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?")
MAXIMUM_VALUES: Final = 200_000
MAXIMUM_CELLS: Final = 256


class InvalidReason(StrEnum):
    MALFORMED_YAML = "MALFORMED_YAML"
    DUPLICATE_KEY = "DUPLICATE_KEY"
    UNSUPPORTED_MERGE_KEY = "UNSUPPORTED_MERGE_KEY"
    NOT_A_WORKFLOW = "NOT_A_WORKFLOW"
    MALFORMED_JOB = "MALFORMED_JOB"
    MALFORMED_MATRIX = "MALFORMED_MATRIX"
    UNKNOWN_NEED = "UNKNOWN_NEED"
    NEEDS_CYCLE = "NEEDS_CYCLE"


class InvalidWorkflowError(Exception):
    """The file is readable, but it is not a workflow that this parser can model."""

    def __init__(self, reason: InvalidReason, detail: str) -> None:
        super().__init__(detail)
        self.reason: InvalidReason = reason
        self.detail: str = detail


@dataclass(frozen=True, slots=True)
class StaticNeeds:
    jobs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Dynamic:
    """A value that only GitHub can evaluate, kept as its source text."""

    text: str


@dataclass(frozen=True, slots=True)
class NoMatrix:
    pass


@dataclass(frozen=True, slots=True)
class Cell:
    values: Mapping[str, JsonValue]
    declared_keys: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class LiteralMatrix:
    cells: tuple[Cell, ...]
    max_parallel: JsonValue


@dataclass(frozen=True, slots=True)
class RunnerJob:
    runs_on: JsonValue


@dataclass(frozen=True, slots=True)
class CalledWorkflow:
    uses: str


@dataclass(frozen=True, slots=True)
class Upload:
    name: str


@dataclass(frozen=True, slots=True)
class Download:
    """The selectors of one download step. None means that the step does not set the key."""

    name: str | None
    pattern: str | None
    artifact_ids: str | None
    run_id: str | None


type Needs = StaticNeeds | Dynamic
type Matrix = NoMatrix | LiteralMatrix | Dynamic
type Work = RunnerJob | CalledWorkflow


@dataclass(frozen=True, slots=True)
class Job:
    """One declared job. `job_key` gives its `key`."""

    key: str
    declared_id: str
    name: str
    needs: Needs
    matrix: Matrix
    work: Work
    condition: str | None
    timeout_minutes: JsonValue
    permissions: JsonValue
    concurrency: JsonValue
    uploads: tuple[Upload, ...]
    downloads: tuple[Download, ...]


@dataclass(frozen=True, slots=True)
class Workflow:
    name: str | None
    triggers: tuple[str, ...]
    permissions: JsonValue
    concurrency: JsonValue
    jobs: tuple[Job, ...]


def job_key(job_id: str) -> str:
    """Return the identifier of a job in the model.

    GitHub ignores the case of a job ID. The model rejects a leading underscore,
    and no job ID contains a colon, so the prefix keeps the identifier unique.
    """
    key = job_id.lower()
    return f"job:{key}" if key.startswith("_") else key


def has_expression(value: JsonValue) -> bool:
    match value:
        case str():
            return "${{" in value
        case list():
            return any(has_expression(item) for item in value)
        case dict():
            return any(has_expression(item) for item in value.values())
        case None | bool() | int() | float():
            return False
        case _ as unreachable:
            assert_never(unreachable)


def text_of(value: JsonValue) -> str:
    """Write a value the way that an expression shows it."""
    match value:
        case None:
            return ""
        case str():
            return value
        case bool():
            return "true" if value else "false"
        case int():
            return str(value)
        case float():
            return f"{value:.15g}"
        case list() | dict():
            return json.dumps(value, ensure_ascii=False)
        case _ as unreachable:
            assert_never(unreachable)


def _plain_scalar(text: str) -> JsonValue:
    if text in {"", "~", "null", "Null", "NULL"}:
        return None
    if text in {"true", "True", "TRUE"}:
        return True
    if text in {"false", "False", "FALSE"}:
        return False
    if INTEGER.fullmatch(text):
        return int(text)
    if FLOAT.fullmatch(text) and math.isfinite(number := float(text)):
        return number
    return text


@dataclass(slots=True)
class _Converter:
    """Convert YAML nodes. A shared alias converts once, and its expanded size stays bounded."""

    finished: dict[int, tuple[JsonValue, int]] = field(default_factory=dict)
    active: set[int] = field(default_factory=set)

    def convert(self, node: yaml.Node) -> tuple[JsonValue, int]:
        known = self.finished.get(id(node))
        if known is not None:
            return known
        if id(node) in self.active:
            raise InvalidWorkflowError(
                InvalidReason.MALFORMED_YAML, f"an alias contains itself at {_position(node)}"
            )
        self.active.add(id(node))
        result = self._build(node)
        self.active.remove(id(node))
        if result[1] > MAXIMUM_VALUES:
            raise InvalidWorkflowError(
                InvalidReason.MALFORMED_YAML, f"aliases expand to more than {MAXIMUM_VALUES} values"
            )
        self.finished[id(node)] = result
        return result

    def _build(self, node: yaml.Node) -> tuple[JsonValue, int]:
        if isinstance(node, yaml.ScalarNode):
            text = str(node.value)
            return (_plain_scalar(text) if node.style is None else text), 1
        if isinstance(node, yaml.SequenceNode):
            items = [self.convert(item) for item in node.value]
            return [value for value, _ in items], 1 + sum(size for _, size in items)
        if isinstance(node, yaml.MappingNode):
            return self._mapping(node)
        raise InvalidWorkflowError(InvalidReason.MALFORMED_YAML, f"unknown node {node.tag}")

    def _mapping(self, node: yaml.MappingNode) -> tuple[JsonValue, int]:
        result: dict[str, JsonValue] = {}
        size = 1
        for key_node, value_node in node.value:
            if not isinstance(key_node, yaml.ScalarNode):
                raise InvalidWorkflowError(
                    InvalidReason.MALFORMED_YAML, f"a key is not a scalar at {_position(key_node)}"
                )
            key = str(key_node.value)
            if key == "<<" and key_node.style is None:
                raise InvalidWorkflowError(
                    InvalidReason.UNSUPPORTED_MERGE_KEY, f"merge key at {_position(key_node)}"
                )
            if key in result:
                raise InvalidWorkflowError(
                    InvalidReason.DUPLICATE_KEY, f"{key} at {_position(key_node)}"
                )
            result[key], value_size = self.convert(value_node)
            size += value_size
        return result, size


def _position(node: yaml.Node) -> str:
    return f"line {node.start_mark.line + 1}, column {node.start_mark.column + 1}"


def read_yaml(text: str) -> JsonValue:
    try:
        node = yaml.compose(text, Loader=yaml.SafeLoader)
        return None if node is None else _Converter().convert(node)[0]
    except yaml.YAMLError as error:
        detail = " ".join(str(error).split())
        raise InvalidWorkflowError(InvalidReason.MALFORMED_YAML, detail) from error
    except RecursionError as error:
        raise InvalidWorkflowError(
            InvalidReason.MALFORMED_YAML, "the values nest too deeply"
        ) from error


def _optional_text(value: JsonValue) -> str | None:
    return None if value is None else text_of(value)


def _expression_only(value: JsonValue) -> Dynamic | None:
    return Dynamic(value) if isinstance(value, str) and has_expression(value) else None


def _needs(job_id: str, value: JsonValue) -> Needs:
    items: Sequence[JsonValue]
    match value:
        case None:
            items = ()
        case str():
            items = (value,)
        case list():
            items = value
        case bool() | int() | float() | dict():
            raise InvalidWorkflowError(
                InvalidReason.MALFORMED_JOB, f"{job_id}.needs is not a job ID or a list"
            )
        case _ as unreachable:
            assert_never(unreachable)
    names = [item for item in items if isinstance(item, str)]
    if len(names) != len(items):
        raise InvalidWorkflowError(
            InvalidReason.MALFORMED_JOB, f"{job_id}.needs contains a value that is not a job ID"
        )
    if any(has_expression(name) for name in names):
        return Dynamic(text_of(value))
    return StaticNeeds(tuple(dict.fromkeys(job_key(name) for name in names)))


def _entries(job_id: str, key: str, value: JsonValue) -> list[dict[str, JsonValue]]:
    if value is None:
        return []
    entries = (
        [item for item in value if isinstance(item, dict)] if isinstance(value, list) else None
    )
    if entries is None or not isinstance(value, list) or len(entries) != len(value):
        raise InvalidWorkflowError(
            InvalidReason.MALFORMED_MATRIX, f"{job_id}.strategy.matrix.{key} is not a list of maps"
        )
    return entries


def _same(left: JsonValue, right: JsonValue) -> bool:
    # Python compares True and 1 as equal. The JSON text keeps them apart.
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def _agrees(entry: Mapping[str, JsonValue], values: Mapping[str, JsonValue]) -> bool:
    return all(key in values and _same(item, values[key]) for key, item in entry.items())


def _axes(job_id: str, matrix: Mapping[str, JsonValue]) -> dict[str, list[JsonValue]]:
    axes: dict[str, list[JsonValue]] = {}
    for key, value in matrix.items():
        if key in {"include", "exclude"}:
            continue
        if not isinstance(value, list) or not value:
            raise InvalidWorkflowError(
                InvalidReason.MALFORMED_MATRIX,
                f"{job_id}.strategy.matrix.{key} is not a list with values",
            )
        axes[key] = value
    if math.prod(len(values) for values in axes.values()) > MAXIMUM_CELLS:
        raise InvalidWorkflowError(
            InvalidReason.MALFORMED_MATRIX, f"{job_id} has more than {MAXIMUM_CELLS} cells"
        )
    return axes


def _cells(job_id: str, matrix: Mapping[str, JsonValue]) -> tuple[Cell, ...]:
    """Expand the axes, remove each excluded cell, then apply each include entry."""
    axes = _axes(job_id, matrix)
    keys = tuple(axes)
    excluded = _entries(job_id, "exclude", matrix.get("exclude"))
    # The product of no axes is one empty cell, but a matrix without axes has only its includes.
    products: list[dict[str, JsonValue]] = [{}] if axes else []
    for key, values in axes.items():
        products = [{**cell, key: value} for cell in products for value in values]
    originals = [cell for cell in products if not any(_agrees(entry, cell) for entry in excluded)]
    extended = [dict(values) for values in originals]
    added: list[Cell] = []
    for entry in _entries(job_id, "include", matrix.get("include")):
        shared = {key: value for key, value in entry.items() if key in axes}
        targets = [index for index, values in enumerate(originals) if _agrees(shared, values)]
        for index in targets:
            extended[index].update(entry)
        if not targets:
            added.append(Cell(entry, tuple(entry)))
    cells = (*(Cell(values, keys) for values in extended), *added)
    if not cells or len(cells) > MAXIMUM_CELLS:
        raise InvalidWorkflowError(
            InvalidReason.MALFORMED_MATRIX,
            f"{job_id} has {len(cells)} matrix cells; GitHub accepts 1 to {MAXIMUM_CELLS}",
        )
    return cells


def _matrix(job_id: str, strategy: JsonValue) -> Matrix:
    dynamic = _expression_only(strategy)
    if dynamic is not None or strategy is None:
        return dynamic or NoMatrix()
    if not isinstance(strategy, dict):
        raise InvalidWorkflowError(
            InvalidReason.MALFORMED_MATRIX, f"{job_id}.strategy is not a map"
        )
    matrix = strategy.get("matrix")
    if matrix is None:
        return NoMatrix()
    if has_expression(matrix):
        return Dynamic(text_of(matrix))
    if not isinstance(matrix, dict):
        raise InvalidWorkflowError(
            InvalidReason.MALFORMED_MATRIX, f"{job_id}.strategy.matrix is not a map"
        )
    return LiteralMatrix(_cells(job_id, matrix), strategy.get("max-parallel"))


def _work(job_id: str, job: Mapping[str, JsonValue]) -> Work:
    uses, runs_on = job.get("uses"), job.get("runs-on")
    if isinstance(uses, str) and runs_on is None:
        return CalledWorkflow(uses)
    if uses is None and runs_on is not None:
        return RunnerJob(runs_on)
    raise InvalidWorkflowError(
        InvalidReason.MALFORMED_JOB, f"{job_id} must set exactly one of runs-on and uses"
    )


def _transfers(job_id: str, steps: JsonValue) -> tuple[tuple[Upload, ...], tuple[Download, ...]]:
    uploads: list[Upload] = []
    downloads: list[Download] = []
    if steps is not None and not isinstance(steps, list):
        raise InvalidWorkflowError(InvalidReason.MALFORMED_JOB, f"{job_id}.steps is not a list")
    for step in steps or []:
        if not isinstance(step, dict):
            raise InvalidWorkflowError(
                InvalidReason.MALFORMED_JOB, f"{job_id}.steps contains a value that is not a map"
            )
        action = text_of(step.get("uses")).partition("@")[0].lower()
        inputs = step.get("with")
        selected = inputs if isinstance(inputs, dict) else {}
        if action == "actions/upload-artifact":
            uploads.append(Upload(_optional_text(selected.get("name")) or "artifact"))
        elif action == "actions/download-artifact":
            downloads.append(
                Download(
                    name=_optional_text(selected.get("name")),
                    pattern=_optional_text(selected.get("pattern")),
                    artifact_ids=_optional_text(selected.get("artifact-ids")),
                    run_id=_optional_text(selected.get("run-id")),
                )
            )
    return tuple(uploads), tuple(downloads)


def _job(job_id: str, value: JsonValue) -> Job:
    if not JOB_ID.fullmatch(job_id):
        raise InvalidWorkflowError(InvalidReason.MALFORMED_JOB, f"{job_id!r} is not a job ID")
    if not isinstance(value, dict):
        raise InvalidWorkflowError(InvalidReason.MALFORMED_JOB, f"{job_id} is not a map")
    uploads, downloads = _transfers(job_id, value.get("steps"))
    return Job(
        key=job_key(job_id),
        declared_id=job_id,
        name=_optional_text(value.get("name")) or job_id,
        needs=_needs(job_id, value.get("needs")),
        matrix=_matrix(job_id, value.get("strategy")),
        work=_work(job_id, value),
        condition=_optional_text(value.get("if")),
        timeout_minutes=value.get("timeout-minutes"),
        permissions=value.get("permissions"),
        concurrency=value.get("concurrency"),
        uploads=uploads,
        downloads=downloads,
    )


def _triggers(value: JsonValue) -> tuple[str, ...]:
    match value:
        case str():
            return (value,)
        case list():
            return tuple(text_of(item) for item in value)
        case dict():
            return tuple(value)
        case None | bool() | int() | float():
            raise InvalidWorkflowError(
                InvalidReason.NOT_A_WORKFLOW, "the file has no `on` triggers"
            )
        case _ as unreachable:
            assert_never(unreachable)


def _check_graph(jobs: Sequence[Job]) -> None:
    keys = {job.key for job in jobs}
    edges = {job.key: job.needs.jobs if isinstance(job.needs, StaticNeeds) else () for job in jobs}
    unknown = [
        f"{key} needs {need}" for key, needs in edges.items() for need in needs if need not in keys
    ]
    if unknown:
        raise InvalidWorkflowError(InvalidReason.UNKNOWN_NEED, "; ".join(unknown))
    try:
        graphlib.TopologicalSorter(edges).prepare()
    except graphlib.CycleError as error:
        cycle: Sequence[str] = error.args[1]
        raise InvalidWorkflowError(InvalidReason.NEEDS_CYCLE, " -> ".join(cycle)) from error


def parse_workflow(text: str) -> Workflow:
    """Return the declared facts, or raise `InvalidWorkflowError` with a closed reason."""
    document = read_yaml(text)
    if not isinstance(document, dict):
        raise InvalidWorkflowError(InvalidReason.NOT_A_WORKFLOW, "the file is not a map")
    triggers = _triggers(document.get("on"))
    raw_jobs = document.get("jobs")
    if not isinstance(raw_jobs, dict) or not raw_jobs:
        raise InvalidWorkflowError(InvalidReason.NOT_A_WORKFLOW, "the file has no jobs")
    jobs = tuple(_job(job_id, value) for job_id, value in raw_jobs.items())
    if len({job.key for job in jobs}) != len(jobs):
        raise InvalidWorkflowError(
            InvalidReason.DUPLICATE_KEY, "two job IDs differ only in their case"
        )
    _check_graph(jobs)
    return Workflow(
        name=_optional_text(document.get("name")),
        triggers=triggers,
        permissions=document.get("permissions"),
        concurrency=document.get("concurrency"),
        jobs=jobs,
    )


def _property(cell: Cell, path: str) -> JsonValue:
    value: JsonValue = dict(cell.values)
    for name in path.removeprefix(".").split("."):
        # GitHub evaluates an absent property to an empty value.
        value = value.get(name) if isinstance(value, dict) else None
    return value


def apply_cell(value: JsonValue, cell: Cell) -> JsonValue:
    """Replace each plain `matrix.<property>` expression. Other expressions stay as text."""
    match value:
        case str():
            whole = MATRIX_PROPERTY.fullmatch(value)
            if whole:
                return _property(cell, whole[1])
            return MATRIX_PROPERTY.sub(lambda found: text_of(_property(cell, found[1])), value)
        case list():
            return [apply_cell(item, cell) for item in value]
        case dict():
            return {key: apply_cell(item, cell) for key, item in value.items()}
        case None | bool() | int() | float():
            return value
        case _ as unreachable:
            assert_never(unreachable)


def leaves(value: JsonValue) -> list[str]:
    match value:
        case list():
            return [leaf for item in value for leaf in leaves(item)]
        case dict():
            return [leaf for item in value.values() for leaf in leaves(item)]
        case None | bool() | int() | float() | str():
            return [text_of(value)]
        case _ as unreachable:
            assert_never(unreachable)
