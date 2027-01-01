"""The source validator and the pinned xchg accept the same governed actions.

`tools/skill-facts.mjs` is the first gate for a `skill.json`, and xchg is the last. The cases
come from xchg at the pin: its reviewed pattern table, its costly patterns, its sidecar
documents, and its pattern generator. Both readers get the bytes of one complete document for each case,
and must refuse the same part of it. The searches of both must also give one answer for each
accepted pattern and text, within the number of steps that `tools/governs-match.mjs` states. When `XCHG_HOME` is set, the cases and the verdicts come
from that checkout instead of the pin.
"""

from __future__ import annotations

import importlib
import json
import re
import subprocess
import sys
from functools import cache
from pathlib import Path
from random import Random
from types import FunctionType, ModuleType
from typing import TYPE_CHECKING, TypedDict

import pytest

# The modules in `tools` import each other by name. The end of the path hides no other module.
sys.path.append(str(Path(__file__).resolve().parents[1]))
sys.path.append(str(Path(__file__).resolve().parents[2] / "source/hooks"))

import governs_grammar
import governs_matcher
from governs_grammar import AttributeKindError, attribute, expression
from governs_matcher import UnsupportedImportError, renamed
from xchg_governs import Pattern
from xchg_ir import items, record, records, string, strings
from xchg_jsonvalue import Rejected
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
SEARCH = """
import { readFileSync } from 'node:fs';
import { GovernedPattern } from './tools/governs-match.mjs';
const pairs = JSON.parse(readFileSync(0, 'utf8'));
console.log(JSON.stringify(pairs.map(([source, text]) => {
  const parsed = GovernedPattern.parse(source);
  if (parsed.type === 'NOT_PORTABLE') throw new Error(`${source} ${parsed.reason}`);
  const { found, visits } = parsed.pattern.search(text);
  return { found, visits };
})));
"""
# Texts that a hook or a trace can hold and an example cannot, with the characters on which engines differ.
UNUSUAL = ("\n", "\r", "\t", "\v", "\u00a0", "\u00e9", "\u017f", "\u212a", "\U0001f600")
WANTED = 3
DRAWS = 100
CHARACTERS = (*map(chr, range(ord(" "), ord("~") + 1)), *UNUSUAL)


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


def test_the_costly_patterns_of_xchg_get_one_verdict(
    verdict: Callable[[bytes], str], tmp_path: Path
) -> None:
    cases = [document(pattern, text) for pattern, text in costly_pairs()]
    expected = [verdict(case) for case in cases]
    assert {*expected} == {"accepted", "pattern", "example"}
    assert validator(tmp_path, cases) == expected


def costly_pairs() -> list[tuple[str, str]]:
    """The pairs that hold an engine that backtracks, from the cost test of the checkout."""
    costs = importlib.import_module("test_pattern_cost")
    text = attribute(costs, "RUN", str)
    rows = record(json.loads(json.dumps(attribute(costs, "COSTLY", object))))
    assert rows
    return [(string(items(row)[0]), text) for row in rows.values()]


@pytest.fixture
def finds(verdict: Callable[[bytes], str]) -> Callable[[str, str], bool]:
    """What the search of xchg answers for an accepted pattern and any text."""
    _ = verdict
    pattern = attribute(importlib.import_module("xchg.governs"), "Pattern", type)
    return lambda source, text: pattern(source, "case").found_in(text) is True


def differing_searches(
    pairs: Sequence[tuple[str, str]], finds: Callable[[str, str], bool]
) -> list[tuple[str, str]]:
    """The first pairs on which the two searches differ, or the Node search exceeds its bound."""
    result = subprocess.run(
        ("node", "--input-type=module", "--eval", SEARCH),
        cwd=ROOT,
        input=json.dumps(pairs),
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    answers = records(json.loads(result.stdout))
    return [
        (source, text)
        for (source, text), answer in zip(pairs, answers, strict=True)
        if answer["found"] is not finds(source, text)
        or integer(answer["visits"]) > (len(source) + 1) * (len(text) + 1)
    ][:5]


def integer(value: object) -> int:
    assert isinstance(value, int)
    return value


def mutated(random: Random, text: str) -> str:
    """The text with one character put in or replaced, often at the end, where `$` looks."""
    at = random.choice((len(text), random.randrange(len(text) + 1)))
    return text[:at] + random.choice((*UNUSUAL, *"aBk_-. ")) + text[at + random.randrange(2) :]


@cache
def taken(atom: str) -> list[str]:
    return [text for text in CHARACTERS if re.fullmatch(atom, text, re.ASCII)] or [""]


def built(random: Random, source: str, token: re.Pattern[str]) -> str:
    """A text that takes one way through the pattern. Its assertions can still refuse the text."""
    flag = "(?i)" if source.startswith("(?i)") else ""
    groups = [[""]]
    for part in token.finditer(source, len(flag)):
        atom, repeat, opening, closing, _, bar, _ = part.groups()
        if atom:
            count = re.match(r"\{([0-9]+)", repeat)
            low = int(count[1]) if count else int(repeat[:1] in {"", "+"})
            groups[-1][-1] += random.choice(taken(flag + atom)) * (low + random.randrange(2))
        elif opening:
            groups.append([""])
        elif bar:
            groups[-1].append("")
        elif closing:
            branch = random.choice(groups.pop())
            groups[-1][-1] += branch
    return random.choice(groups[0])


def generated_pairs(
    table: Table, finds: Callable[[str, str], bool], token: re.Pattern[str]
) -> list[tuple[str, str]]:
    """Each generated pattern with its own texts, a mutation of each, and further texts.

    The generator gives many patterns no text that they find, or none that they miss. More texts
    are made until a pattern has `WANTED` of both. Some patterns, such as `a*`, miss no text, and
    some, such as `a^`, find none.
    """
    random = Random(0)  # noqa: S311 - a repeatable sample, not a secret
    pairs: list[tuple[str, str]] = []
    both = 0
    for row in table["accepted"]:
        source = row["pattern"]
        own = [*row["found"], *row["absent"]]
        answers = {text: finds(source, text) for text in own}
        answers |= {text: finds(source, text) for text in (mutated(random, text) for text in own)}
        for _ in range(DRAWS):
            sides = [*answers.values()]
            if min(sides.count(True), sides.count(False)) >= WANTED:
                break
            way = random.choice(("", "", "a", ".", "\n")) + built(random, source, token)
            run = random.choice(CHARACTERS) * random.randrange(4)
            text = random.choice((way, mutated(random, way), run))
            answers[text] = finds(source, text)
        both += {*answers.values()} == {True, False}
        pairs += [(source, text) for text in answers]
    # Fewer patterns with both answers would prove little.
    assert both > len(table["accepted"]) // 2
    return pairs


def test_both_searches_give_one_answer(
    home: Path, verdict: Callable[[bytes], str], finds: Callable[[str, str], bool]
) -> None:
    reviewed = read_table(json.loads((home / "conformance/patterns.json").read_bytes()))
    sample = attribute(importlib.import_module("patternsample"), "sample", FunctionType)
    token = re.compile(expression(importlib.import_module("xchg.governs"), "TOKEN"))
    costly = [
        pair for pair in costly_pairs() if verdict(document(*pair)) in {"accepted", "example"}
    ]
    assert costly
    pairs = [
        *(
            (row["pattern"], text + end)
            for row in reviewed["accepted"]
            for text in (*row["found"], *row["absent"])
            for end in ("", *UNUSUAL)
        ),
        *costly,
        *generated_pairs(read_table(sample(SAMPLE)), finds, token),
    ]
    assert differing_searches(pairs, finds) == []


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


def test_the_copy_for_hooks_answers_every_case_of_xchg(home: Path) -> None:
    """Each row of the pattern table states its answer, so neither search is the judge."""
    table = read_table(json.loads((home / "conformance/patterns.json").read_bytes()))
    assert table["accepted"]
    assert table["rejected"]
    wrong = [
        (row["pattern"], text, expected)
        for row in table["accepted"]
        for expected, texts in ((True, row["found"]), (False, row["absent"]))
        for text in texts
        if Pattern(row["pattern"], "case").found_in(text) is not expected
    ]
    assert wrong == []
    for row in table["rejected"]:
        with pytest.raises(Rejected, match=r"^case"):
            _ = Pattern(row["pattern"], "case")


def test_the_copy_for_hooks_is_the_code_of_xchg(home: Path) -> None:
    """The pattern table cannot hold every rule: no row of it has a text with a line break."""
    written = governs_matcher.copies(home)
    assert written.keys() == {"xchg_governs.py", "xchg_jsonvalue.py"}
    drifted = [
        name
        for name, text in written.items()
        if (governs_matcher.OUTPUT / name).read_text(encoding="utf-8") != text
    ]
    assert drifted == []


def test_the_copy_for_hooks_is_never_made_from_an_override(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(governs_matcher, "OUTPUT", tmp_path)
    monkeypatch.setenv("XCHG_HOME", str(home))
    assert governs_matcher.main() == 1
    assert list(tmp_path.iterdir()) == []


def test_the_copy_for_hooks_changes_only_the_names_of_modules() -> None:
    text = "from xchg.values import (\n    a,\n)\nif A:\n    from xchg.names import b\n"
    copy, needed = renamed("governs", text)
    assert copy == (
        "# Written by tools/governs_matcher.py from src/xchg/governs.py of the pinned xchg.\n"
        "from xchg_values import (\n    a,\n)\nif A:\n    from xchg_names import b\n"
    )
    assert needed == {"values", "names"}


@pytest.mark.parametrize(
    "line", ["import xchg.values", "from xchg import values", "from . import a", "from .a import b"]
)
def test_an_import_that_a_hook_cannot_resolve_stops_the_copy(line: str) -> None:
    with pytest.raises(UnsupportedImportError, match=r"^UNSUPPORTED_IMPORT: src/xchg/x\.py line 2"):
        _ = renamed("x", f"import json\n{line}\n")
