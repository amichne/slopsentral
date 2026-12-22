"""Replay answers that Kast 0.0.5729 gave for a small Gradle project, and near misses of them.

`fixtures/kast-answers` holds the recorded answers without their execution budgets. No test here
starts Kast, so none shows that a later Kast build still answers in this shape.
"""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
ANSWERS = Path(__file__).resolve().parent / "fixtures/kast-answers"

type Json = dict[str, object]
type Capture = pytest.CaptureFixture[str]

EDGE: Json = {
    "id": "app-legacy",
    "reason": "The app no longer uses the legacy client.",
    "declared_in": "legacy",
    "used_in": "app",
    "source_set": "main",
}


def load_script() -> ModuleType:
    path = SCRIPTS / "kotlin_reference_edges.py"
    spec = importlib.util.spec_from_file_location("kotlin_reference_edges", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


edges: ModuleType = load_script()


def answer(name: str) -> Json:
    return cast("Json", json.loads((ANSWERS / f"{name}.json").read_text(encoding="utf-8")))


def rule_file(directory: Path, *entries: Json) -> Path:
    path = directory / "edges.json"
    document = {"schema_version": 1, "forbidden_references": list(entries)}
    _ = path.write_text(json.dumps(document), encoding="utf-8")
    return path


def replay(directory: Path, replies: dict[str, tuple[int, object]], contract: int = 24) -> Path:
    """Write a command that gives the recorded reply for the directory in `--relation-in`."""
    data = {key: [code, json.dumps(reply)] for key, (code, reply) in replies.items()}
    program = directory / "kast"
    _ = program.write_text(
        f"""#!{sys.executable}
import json, sys
if sys.argv[1] == "describe":
    print(json.dumps({{"public_contract_version": {contract}}}))
    raise SystemExit(0)
code, reply = {data!r}[sys.argv[sys.argv.index("--relation-in") + 1]]
print(reply)
raise SystemExit(code)
""",
        encoding="utf-8",
    )
    program.chmod(0o755)
    return program


def run(capsys: Capture, *arguments: str | Path) -> tuple[int, Json]:
    code = edges.main([str(argument) for argument in arguments])
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    return code, cast("Json", json.loads(lines[0]))


def only_edge(evidence: Json) -> Json:
    (edge,) = cast("list[Json]", evidence["edges"])
    return edge


def ask(tmp_path: Path, capsys: Capture, code: int, reply: object) -> tuple[int, Json]:
    kast = replay(tmp_path, {"app": (code, reply)})
    rules = rule_file(tmp_path, EDGE)
    return run(capsys, rules, "--workspace", tmp_path, "--kast", kast)


def test_complete_empty_answer_holds(tmp_path: Path, capsys: Capture) -> None:
    code, evidence = ask(tmp_path, capsys, 0, answer("held"))
    assert (code, evidence["type"]) == (0, "HELD")
    assert only_edge(evidence) == {**EDGE, "type": "HELD", "complete": True, "uses": []}


def test_violation_lists_every_use_with_an_import(tmp_path: Path, capsys: Capture) -> None:
    code, evidence = ask(tmp_path, capsys, 0, answer("violated"))
    assert (code, evidence["type"]) == (1, "VIOLATED")
    uses = cast("list[Json]", only_edge(evidence)["uses"])
    assert [(use["context"], use["owner"]) for use in uses] == [
        ("IMPORT", None),
        ("CODE", "demo.app.leak"),
        ("CODE", "demo.app.leak"),
    ]


def test_unfinished_answer_with_proven_uses_is_a_violation(tmp_path: Path, capsys: Capture) -> None:
    code, evidence = ask(tmp_path, capsys, 10, answer("violated-incomplete"))
    edge = only_edge(evidence)
    assert (code, edge["type"], edge["complete"], edge["confirmed"]) == (1, "VIOLATED", False, 3)
    assert edge["cause"] == "COMPLETION_UNPROVEN: UNRESOLVED_TARGET"


@pytest.mark.parametrize(
    ("name", "cause"),
    [
        ("scope-absent", "COMPLETION_UNPROVEN: SCOPE_DIRECTORY_ABSENT"),
        ("nothing-declared", "RELATION_SEED_EMPTY"),
        ("root-not-imported", "DISCOVERY_SOURCE_ROOT_NOT_IMPORTED"),
        ("not-gradle", "OUT_OF_SCOPE"),
    ],
)
def test_recorded_refusals_do_not_hold(
    tmp_path: Path, capsys: Capture, name: str, cause: str
) -> None:
    code, evidence = ask(tmp_path, capsys, 10, answer(name))
    assert (code, evidence["type"]) == (2, "NOT_ESTABLISHED")
    assert only_edge(evidence)["cause"] == cause


HELD: Json = answer("held")
COMPLETE: Json = cast("Json", HELD["completeness"])


@pytest.mark.parametrize(
    ("code", "reply"),
    [
        pytest.param(10, HELD, id="status-says-partial"),
        pytest.param(0, {**HELD, "items": None}, id="no-items"),
        pytest.param(0, {**HELD, "items": [{"target": "demo.Legacy"}]}, id="unread-row"),
        pytest.param(0, {**HELD, "completeness": {**COMPLETE, "total": 3}}, id="missing-rows"),
        pytest.param(
            0, {**HELD, "completeness": {**COMPLETE, "gaps": ["OMISSIONS"]}}, id="complete-with-gap"
        ),
        pytest.param(
            0,
            {**HELD, "completeness": {"state": "PARTIAL", "gaps": ["OMISSIONS"]}},
            id="partial-with-success-status",
        ),
        pytest.param(0, {}, id="empty"),
        pytest.param(0, [], id="not-an-object"),
    ],
)
def test_near_misses_of_a_pass_do_not_hold(
    tmp_path: Path, capsys: Capture, code: int, reply: object
) -> None:
    status, evidence = ask(tmp_path, capsys, code, reply)
    assert (status, evidence["type"]) == (2, "NOT_ESTABLISHED")


def test_one_open_edge_keeps_the_run_open_and_a_violation_decides_it(
    tmp_path: Path, capsys: Capture
) -> None:
    def edge(name: str) -> Json:
        return {**EDGE, "id": name, "used_in": name}

    kast = replay(
        tmp_path,
        {
            "held": (0, answer("held")),
            "open": (10, answer("scope-absent")),
            "violated": (0, answer("violated")),
        },
    )
    options = ("--workspace", tmp_path, "--kast", kast)
    code, evidence = run(capsys, rule_file(tmp_path, edge("held"), edge("open")), *options)
    assert (code, evidence["type"]) == (2, "NOT_ESTABLISHED")
    entries = (edge("open"), edge("violated"), edge("held"))
    code, evidence = run(capsys, rule_file(tmp_path, *entries), *options)
    assert (code, evidence["type"]) == (1, "VIOLATED")
    kinds = [item["type"] for item in cast("list[Json]", evidence["edges"])]
    assert kinds == ["NOT_ESTABLISHED", "VIOLATED", "HELD"]


def test_timeout_is_not_established() -> None:
    verdict = edges.judge(edges.TimedOut(5))
    assert edges.outcome_of(verdict) == "NOT_ESTABLISHED"
    assert verdict.cause.startswith("TIMEOUT")


def test_other_contract_is_refused_before_any_question(tmp_path: Path, capsys: Capture) -> None:
    kast = replay(tmp_path, {}, contract=17)
    rules = rule_file(tmp_path, EDGE)
    code, evidence = run(capsys, rules, "--workspace", tmp_path, "--kast", kast)
    assert (code, evidence["type"]) == (2, "UNSUPPORTED_CONTRACT")


def test_broken_kast_is_unavailable(tmp_path: Path, capsys: Capture) -> None:
    kast = tmp_path / "kast"
    _ = kast.write_text("#!/bin/bash\necho 'the installation is unavailable' >&2\nexit 9\n")
    kast.chmod(0o755)
    code, evidence = run(capsys, rule_file(tmp_path, EDGE), "--kast", kast)
    assert (code, evidence["type"]) == (2, "KAST_UNAVAILABLE")


def test_absent_kast_is_unavailable(tmp_path: Path, capsys: Capture) -> None:
    code, evidence = run(capsys, rule_file(tmp_path, EDGE), "--kast", tmp_path / "absent")
    assert (code, evidence["type"]) == (2, "KAST_UNAVAILABLE")


@pytest.mark.parametrize(
    "entries",
    [
        (),
        (EDGE, EDGE),
        ({**EDGE, "declared_in": "../other"},),
        ({**EDGE, "used_in": "/srv/app"},),
        ({**EDGE, "source_set": "--declared-effects"},),
        ({**EDGE, "reason": " "},),
        ({**EDGE, "severity": "warning"},),
        ({key: value for key, value in EDGE.items() if key != "source_set"},),
    ],
)
def test_invalid_rules(tmp_path: Path, capsys: Capture, entries: tuple[Json, ...]) -> None:
    code, evidence = run(capsys, rule_file(tmp_path, *entries))
    assert (code, evidence["type"]) == (2, "INVALID_RULES")


@pytest.mark.parametrize(
    ("once", "twice"),
    [
        ('"forbidden_references":', '"forbidden_references": [], "forbidden_references":'),
        ('"declared_in":', '"declared_in": "raw", "declared_in":'),
    ],
)
def test_duplicate_key_does_not_hide_a_rule(
    tmp_path: Path, capsys: Capture, once: str, twice: str
) -> None:
    kast = replay(tmp_path, {"app": (0, HELD)})
    rules = rule_file(tmp_path, EDGE)
    source = rules.read_text(encoding="utf-8")
    assert source.count(once) == 1
    _ = rules.write_text(source.replace(once, twice), encoding="utf-8")
    code, evidence = run(capsys, rules, "--workspace", tmp_path, "--kast", kast)
    assert (code, evidence["type"]) == (2, "INVALID_RULES")


@pytest.mark.parametrize("arguments", [(), ("edges.json", "--timeout-seconds", "0")])
def test_invalid_arguments(capsys: Capture, arguments: tuple[str, ...]) -> None:
    code, evidence = run(capsys, *arguments)
    assert (code, evidence["type"]) == (2, "INVALID_ARGUMENTS")
