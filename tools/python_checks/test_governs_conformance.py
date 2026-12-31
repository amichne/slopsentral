"""The source validator and the pinned xchg accept the same governed actions.

`tools/skill-facts.mjs` is the first gate for a `skill.json`, and xchg is the last. The cases
come from xchg at the pin: its reviewed pattern table, its sidecar documents, and its pattern
generator. Both readers get the bytes of one complete document for each case,
and must refuse the same part of it.
"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypedDict, cast

import pytest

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


class Rejection(Exception):  # noqa: N818 - the name that xchg gives its outcome
    code: str


class Xchg(Protocol):
    """The modules of the pinned checkout that these tests use."""

    decode: Callable[[object, str], object]
    load: Callable[[bytes, str], object]
    Rejected: type[Rejection]
    sample: Callable[[int], Table]


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(sys, "path", [str(ROOT / "tools"), *sys.path])
    return cast("Callable[[], Path]", importlib.import_module("xchg_project").checkout)()


@pytest.fixture
def verdict(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[bytes], str]:
    """The part of a document that xchg refuses, or `accepted`."""
    monkeypatch.setattr(sys, "path", [str(home / "src"), str(home / "tests"), *sys.path])
    facts = cast("Xchg", cast("object", importlib.import_module("xchg.skillfacts")))
    values = cast("Xchg", cast("object", importlib.import_module("xchg.jsonvalue")))
    parts = {"INVALID_PATTERN": "pattern", "EXAMPLE_MISMATCH": "example"}

    def read(document: bytes) -> str:
        try:
            _ = facts.decode(values.load(document, "case"), "case")
        except values.Rejected as rejection:
            return parts.get(rejection.code, "document")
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
    table: Table = json.loads((home / "conformance/patterns.json").read_bytes())
    assert disagreements(tmp_path, table, verdict) == []


def test_generated_patterns_get_one_verdict(
    verdict: Callable[[bytes], str], tmp_path: Path
) -> None:
    generator = cast("Xchg", cast("object", importlib.import_module("patternsample")))
    assert disagreements(tmp_path, generator.sample(SAMPLE), verdict) == []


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
