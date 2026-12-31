"""The source validator and the pinned xchg accept the same governed actions.

`tools/skill-facts.mjs` is the first gate for a `skill.json`, and xchg is the last. The cases
come from xchg at the pin: its reviewed pattern table, its sidecar documents, and its pattern
generator. Both readers get the bytes of one complete document for each case,
and must refuse the same part of it. When `XCHG_HOME` is set, the cases and the verdicts come
from that checkout instead of the pin.
"""

from __future__ import annotations

import importlib
import json
import re
import subprocess
import sys
from pathlib import Path
from types import FunctionType, ModuleType
from typing import TYPE_CHECKING, TypedDict

import pytest

# The modules in `tools` import each other by name. The end of the path hides no other module.
sys.path.append(str(Path(__file__).resolve().parents[1]))

import governs_grammar
from governs_grammar import AttributeKindError, attribute
from xchg_ir import record, records, string, strings
from xchg_project import checkout

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = 400
VALIDATOR = """
import { readFileSync } from 'node:fs';
import { loadSkillFacts } from './tools/skill-facts.mjs';
const directories = readFileSync(0, 'utf8').split('\\n');
console.log(JSON.stringify(directories.map(directory => {
  const result = loadSkillFacts(directory);
  if (result.type === 'SKILL_FACTS_LOADED') return 'accepted';
  return result.issues?.[0].field.split('.').at(-1) ?? 'document';
})));
"""


class Accepted(TypedDict):
    pattern: str
    found: list[str]
    absent: list[str]


class Refused(TypedDict):
    pattern: str


class Table(TypedDict):
    accepted: list[Accepted]
    rejected: list[Refused]


def read_table(value: object) -> Table:
    table = record(value)
    return {
        "accepted": [
            {
                "pattern": string(row["pattern"]),
                "found": strings(row["found"]),
                "absent": strings(row["absent"]),
            }
            for row in records(table["accepted"])
        ],
        "rejected": [{"pattern": string(row["pattern"])} for row in records(table["rejected"])],
    }


@pytest.fixture
def home() -> Path:
    return checkout().home


@pytest.fixture
def verdict(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[bytes], str]:
    """The part of a document that xchg refuses, or `accepted`."""
    monkeypatch.setattr(sys, "path", [str(home / "src"), str(home / "tests"), *sys.path])
    values = importlib.import_module("xchg.jsonvalue")
    decode = attribute(importlib.import_module("xchg.skillfacts"), "decode", FunctionType)
    load = attribute(values, "load", FunctionType)
    rejected = attribute(values, "Rejected", type)
    parts = {"INVALID_PATTERN": "pattern", "EXAMPLE_MISMATCH": "example"}

    def read(document: bytes) -> str:
        try:
            _ = decode(load(document, "case"), "case")
        except Exception as rejection:
            code: object = getattr(rejection, "code", None)
            if not isinstance(rejection, rejected) or not isinstance(code, str):
                raise
            return parts.get(code, "document")
        return "accepted"

    return read


def document(pattern: str, example: str) -> bytes:
    facts = {
        "type": "SKILL_FACTS",
        "schemaVersion": 1,
        "invocation": "IMPLICIT",
        "governs": [{"action": "EDIT", "pattern": pattern, "example": example}],
    }
    return json.dumps(facts).encode()


def documents(table: Table) -> list[bytes]:
    """Each pattern with each of its texts, so a case tests the pattern or the example rule."""
    assert table["accepted"]
    assert table["rejected"]
    return [
        *(
            document(row["pattern"], text)
            for row in table["accepted"]
            for text in (*row["found"], *row["absent"], "a\tb", "caf\u00e9", "a" * 257)
            if text
        ),
        *(document(row["pattern"], "x") for row in table["rejected"]),
    ]


def validator(directory: Path, cases: Sequence[bytes]) -> list[str]:
    """The part of each document that the Node validator refuses first, or `accepted`.

    A pattern that must be refused before a search would hold the process, so it has a limit.
    """
    folders = [directory / str(index) for index in range(len(cases))]
    for folder, case in zip(folders, cases, strict=True):
        folder.mkdir()
        _ = (folder / "skill.json").write_bytes(case)
    result = subprocess.run(
        ("node", "--input-type=module", "--eval", VALIDATOR),
        cwd=ROOT,
        input="\n".join(map(str, folders)),
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    parts: list[str] = json.loads(result.stdout)
    return parts


def disagreements(
    directory: Path, table: Table, verdict: Callable[[bytes], str]
) -> list[tuple[bytes, str, str]]:
    """The first cases on which the two differ, each with what xchg and the validator say."""
    cases = documents(table)
    expected = [verdict(case) for case in cases]
    assert {*expected} == {"accepted", "pattern", "example"}, "a verdict without a case is unproven"
    return [
        (case, wanted, given)
        for case, wanted, given in zip(cases, expected, validator(directory, cases), strict=True)
        if wanted != given
    ][:5]


def test_the_reviewed_patterns_of_xchg_get_one_verdict(
    home: Path, verdict: Callable[[bytes], str], tmp_path: Path
) -> None:
    table = read_table(json.loads((home / "conformance/patterns.json").read_bytes()))
    assert disagreements(tmp_path, table, verdict) == []


def test_generated_patterns_get_one_verdict(
    verdict: Callable[[bytes], str], tmp_path: Path
) -> None:
    sample = attribute(importlib.import_module("patternsample"), "sample", FunctionType)
    table = read_table(sample(SAMPLE))
    assert disagreements(tmp_path, table, verdict) == []


# Documents on which the readers differ outside `governs`, with the reason.
OTHER_RULES = {
    "empty-governs.json": "MODEL_ONLY is an xchg policy that no Slopsentral skill may declare",
    "fractional-version.json": "JSON.parse gives JavaScript the same number for 1.0 and 1",
}


def test_the_sidecar_documents_of_xchg_get_one_verdict(
    home: Path, verdict: Callable[[bytes], str], tmp_path: Path
) -> None:
    corpus = home / "conformance/skill-facts"
    names = {
        path.read_bytes(): path.name
        for kind in ("valid", "invalid")
        for path in sorted((corpus / kind).glob("*.json"))
        if path.name != "expected.json"
    }
    assert names
    pairs = zip(names.items(), validator(tmp_path, list(names)), strict=True)
    differing = {
        name
        for (case, name), given in pairs
        if (verdict(case) == "accepted") != (given == "accepted")
    }
    assert differing == OTHER_RULES.keys()


@pytest.mark.parametrize("repository", [True, False], ids=["repository", "directory"])
def test_the_generator_writes_nothing_from_an_override(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, repository: bool
) -> None:
    override = home
    if not repository:
        override = tmp_path / "xchg"
        override.mkdir()
        (override / "src").symlink_to(home / "src")
    output = tmp_path / "governs-grammar.json"
    monkeypatch.setattr(governs_grammar, "OUTPUT", output)
    monkeypatch.setattr(sys, "path", [*sys.path])
    monkeypatch.setenv("XCHG_HOME", str(override))
    assert governs_grammar.main() == 1
    assert not output.exists()


@pytest.mark.parametrize(
    ("name", "value"),
    [("PORTABLE", "a"), ("TOKEN", re.compile(b"a")), ("LIMITS", {"bars": "1"}), ("LONGEST", None)],
)
def test_the_generator_names_an_attribute_that_it_cannot_read(name: str, value: object) -> None:
    module = ModuleType("governs")
    expressions = ("PORTABLE", "TOKEN", "UNBOUNDED", "VARIABLE", "PRINTABLE")
    readable = {**dict.fromkeys(expressions, re.compile("a")), "LIMITS": {"bars": 1}, "LONGEST": 1}
    vars(module).update(readable)
    assert governs_grammar.read(module).longest == 1
    setattr(module, name, value)
    with pytest.raises(AttributeKindError, match=rf"governs\.{name} is not"):
        _ = governs_grammar.read(module)
