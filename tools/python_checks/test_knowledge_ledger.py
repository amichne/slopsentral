"""Behavior of the claim ledger checker against real temporary Git repositories."""

from __future__ import annotations

import http.server
import json
import shutil
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, override

import knowledge_ledger as ledger
import pytest

from .decoded import table, tables

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

ROOT = Path(__file__).resolve().parents[2]
COMMAND = ROOT / "bin/slopsentral-knowledge"

HOST = """\
# Root

## Rules

Always run the gate before handoff.
Read the [guide](docs/guide.md) for details.

## Other

Unrelated prose.
"""

GUIDE = """\
# Guide

## Steps

Step one.

### Detail

Fine print.

## Later

Closing words.
"""

SECTION = "AGENTS.md#rules"
STATEMENT = "Always run the gate before handoff."


def write(root: Path, name: str, content: str) -> None:
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    _ = target.write_text(content, encoding="utf-8")


def repository(root: Path) -> Path:
    _ = subprocess.run(["git", "init", "--quiet", str(root)], check=True)
    write(root, "AGENTS.md", HOST)
    write(root, "docs/guide.md", GUIDE)
    write(root, "evidence.txt", "alpha\n")
    return root


def claims(root: Path, text: str, name: str = "AGENTS.claims") -> None:
    write(root, name, text)


def claim(identifier: str, *edges: str, statement: str = STATEMENT, host: str = SECTION) -> str:
    body = "".join(f"  {edge}\n" for edge in edges)
    return f'claim {identifier} "{statement}"\n  in {host}\n{body}'


type Document = dict[str, object]


def invoke(root: Path, capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, Document]:
    status = ledger.main(["--repo", str(root), *arguments, "--json"])
    return status, table(json.loads(capsys.readouterr().out))


def verdicts(document: Document) -> Mapping[str, Mapping[str, object]]:
    return {name: table(claim) for name, claim in table(document["claims"]).items()}


def state(document: Document, identifier: str) -> object:
    return verdicts(document)[identifier]["state"]


def causes(document: Document, identifier: str) -> list[dict[str, object]]:
    return tables(verdicts(document)[identifier]["causes"])


def errors(document: Document) -> list[dict[str, object]]:
    assert document["type"] == "INPUT_ERRORS"
    assert "claims" not in document
    return tables(document["errors"])


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return repository(tmp_path / "repo")


# OKF 0.2 concepts


def concept(entries: str, body: str = GUIDE) -> str:
    indented = "".join("  " + line for line in entries.splitlines(keepends=True))
    return (
        "---\ntype: Custom Guide\nverified: {by: 'human:lee'}\nx-slopsentral-claims: |\n"
        + indented
        + "vendor: [one, two] # preserve this\n---\n"
        + body
    )


STEP: str = claim(
    "step", "pins file evidence.txt", statement="Step one.", host="docs/guide.md#steps"
)


def test_okf_and_sidecars_share_evidence_and_dependencies(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "docs/guide.md", concept(STEP))
    claims(repo, claim("gate", "depends-on claim step"))
    assert state(invoke(repo, capsys, "check")[1], "step") == "STALE"
    assert invoke(repo, capsys, "confirm", "step", "gate")[0] == 0
    assert invoke(repo, capsys, "check")[0] == 0
    assert invoke(repo, capsys, "impact", "evidence.txt")[1]["dependents"] == ["gate"]
    write(repo, "evidence.txt", "beta")
    status, report = invoke(repo, capsys, "check")
    assert status == 1
    assert (state(report, "step"), state(report, "gate")) == ("STALE", "SUSPECT")
    [root] = tables(invoke(repo, capsys, "why", "gate")[1]["roots"])
    assert root["path"] == ["gate", "step"]
    assert invoke(repo, capsys, "retract", "step")[0] == 1
    (repo / "evidence.txt").unlink()
    assert state(invoke(repo, capsys, "check")[1], "step") == "BROKEN"
    write(repo, "docs/guide.md", concept(STEP, GUIDE.replace("Step one.", "New step.")))
    assert state(invoke(repo, capsys, "check")[1], "step") == "DETACHED"


def test_okf_mixed_dependency_cycle_fails_before_confirmation(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    claims(repo, claim("gate", "depends-on claim step"))
    write(repo, "docs/guide.md", concept(STEP + "  depends-on claim gate\n"))
    status, report = invoke(repo, capsys, "confirm", "step")
    assert status == 2
    assert errors(report)[0]["kind"] == "CYCLE"
    assert not (repo / "knowledge.lock").exists()


def test_okf_reference_must_name_a_claim_in_the_target_concept(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    claims(repo, claim("gate"))
    write(repo, "docs/guide.md", concept(STEP))
    write(repo, "AGENTS.md", HOST + "[gate](docs/guide.md?x-slopsentral-claim=gate)\n")
    status, report = invoke(repo, capsys, "check")
    assert status == 2
    assert errors(report)[0]["kind"] == "UNKNOWN_CLAIM"


def test_okf_retract_cannot_follow_an_alias_into_unrelated_metadata(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = (
        concept(STEP)
        .replace("x-slopsentral-claims: |", "notes: &notes |")
        .replace("vendor:", "x-slopsentral-claims: *notes\nvendor:")
    )
    write(repo, "docs/guide.md", text)
    status, report = invoke(repo, capsys, "retract", "step")
    assert status == 2
    assert errors(report)[0]["kind"] == "SYNTAX"
    assert (repo / "docs/guide.md").read_text() == text


def test_okf_duplicate_ids_name_both_declarations(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "docs/guide.md", concept(STEP))
    claims(repo, claim("step"))
    status, report = invoke(repo, capsys, "check")
    assert status == 2
    assert errors(report) == [
        {
            "kind": "DUPLICATE_ID",
            "id": "step",
            "locations": [
                {"path": "AGENTS.claims", "line": 1},
                {"path": "docs/guide.md", "line": 5},
            ],
        }
    ]


def test_okf_citations_bind_mentions_and_reject_duplicate_evidence(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "docs/guide.md", concept(STEP))
    citation = "[first step](docs/guide.md?x-slopsentral-claim=step#steps)"
    write(repo, "AGENTS.md", HOST + f"\nSee the {citation}.\n")
    assert invoke(repo, capsys, "confirm", "step")[0] == 0
    assert invoke(repo, capsys, "check")[0] == 0
    write(repo, "AGENTS.md", HOST + f"\nRead the {citation} and [proof](evidence.txt).\n")
    status, report = invoke(repo, capsys, "check")
    assert status == 1
    assert mention(report, "step")["state"] == "STALE"
    assert report["duplicates"] == [
        {
            "kind": "DUPLICATE_REFERENCE",
            "claim": "step",
            "source": "AGENTS.md",
            "line": 12,
            "target": "evidence.txt",
        }
    ]


def test_okf_retraction_preserves_metadata_body_and_other_claims(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = claim("later", statement="Closing words.", host="docs/guide.md#later")
    path = repo / "docs/guide.md"
    _ = path.write_bytes(concept(STEP + other).replace("\n", "\r\n").encode())
    for name, remaining in [("step", other), ("later", "")]:
        assert invoke(repo, capsys, "retract", name)[0] == 0
        assert path.read_bytes() == concept(remaining).replace("\n", "\r\n").encode()
        assert invoke(repo, capsys, "check")[0] == 0


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("type: Custom Guide", "type: ''"),
        ("type: Custom Guide", "type: []"),
        ("type: Custom Guide", "title: Example"),
        ("type: Custom Guide", "type: ["),
        ("x-slopsentral-claims: |", "x-slopsentral-claims: >"),
        ("x-slopsentral-claims: |", "x-slopsentral-claims: |\nx-slopsentral-claims: |"),
        ("docs/guide.md#steps", "AGENTS.md#rules"),
        ("pins file", "pin file"),
        ("---\n# Guide", "# Guide"),
    ],
)
def test_invalid_okf_extension_fails_closed(
    repo: Path, capsys: pytest.CaptureFixture[str], before: str, after: str
) -> None:
    write(repo, "docs/guide.md", concept(STEP).replace(before, after))
    status, report = invoke(repo, capsys, "confirm", "step")
    assert status == 2
    assert errors(report)[0]["kind"] == "SYNTAX"
    assert not (repo / "knowledge.lock").exists()


def test_okf_agent_guides_reuse_sidecar_pins_and_review_retargeted_mentions(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = claim("gate", "pins file evidence.txt")
    claims(repo, entry)
    nested = "docs/AGENTS.md"
    link = "[rule](../AGENTS.claims#gate)"
    write(repo, nested, concept(STEP.replace("docs/guide.md", nested), GUIDE + link))
    root = HOST + "\n[child](docs/AGENTS.md)\n"
    write(repo, "AGENTS.md", root)
    assert invoke(repo, capsys, "confirm", "step", "gate")[0] == 0
    assert invoke(repo, capsys, "check")[0] == 0
    (repo / "AGENTS.claims").unlink()
    write(repo, "AGENTS.md", concept(entry, root))
    cited = "[rule](../AGENTS.md?x-slopsentral-claim=gate#rules)"
    write(repo, nested, concept(STEP.replace("docs/guide.md", nested), GUIDE + cited))
    status, report = invoke(repo, capsys, "check")
    assert (status, state(report, "gate"), mention(report, "gate")["state"]) == (
        1,
        "VALID",
        "STALE",
    )
    assert invoke(repo, capsys, "confirm", "--mention", nested, "gate")[0] == 0
    assert invoke(repo, capsys, "check")[0] == 0


def test_only_authored_opted_in_concepts_declare_claims(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "AGENTS.md").unlink()
    write(repo, ".gitattributes", "generated.md linguist-generated\n")
    write(repo, "generated.md", concept(STEP))
    write(repo, "other.md", "---\ntitle: Example\n---\n```md\n" + concept(STEP) + "```\n")
    write(repo, "docs/guide.md", concept(STEP))
    assert invoke(repo, capsys, "confirm", "step")[0] == 0
    assert invoke(repo, capsys, "check")[0] == 0
    for reserved in ("index.md", "log.md"):
        write(repo, reserved, concept(STEP.replace("docs/guide.md", reserved)))
        assert errors(invoke(repo, capsys, "check")[1])[0]["kind"] == "SYNTAX"
        (repo / reserved).unlink()


# States


def test_a_confirmed_claim_is_valid_and_check_never_writes_the_lock(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    claims(repo, claim("gate", "pins file evidence.txt", "requires heading docs/guide.md#steps"))
    assert invoke(repo, capsys, "confirm", "gate") == (0, {"type": "CONFIRMED", "claims": ["gate"]})
    lock = (repo / "knowledge.lock").read_bytes()
    status, report = invoke(repo, capsys, "check")
    assert (status, report["ok"], state(report, "gate")) == (0, True, "VALID")
    assert (repo / "knowledge.lock").read_bytes() == lock


def test_an_unconfirmed_pin_is_stale(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    claims(repo, claim("gate", "pins file evidence.txt"))
    status, report = invoke(repo, capsys, "check")
    assert (status, state(report, "gate")) == (1, "STALE")
    assert causes(report, "gate") == [
        {"state": "STALE", "target": "file evidence.txt", "reason": "UNCONFIRMED"}
    ]


def test_changed_evidence_is_stale_until_confirmed(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    claims(repo, claim("gate", "pins file evidence.txt"))
    _ = invoke(repo, capsys, "confirm", "gate")
    write(repo, "evidence.txt", "beta\n")
    status, report = invoke(repo, capsys, "check")
    assert (status, state(report, "gate")) == (1, "STALE")
    assert causes(report, "gate")[0]["reason"] == "CHANGED"
    assert invoke(repo, capsys, "confirm", "gate")[0] == 0
    assert invoke(repo, capsys, "check")[0] == 0


def test_an_edited_host_sentence_is_detached(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    claims(repo, claim("gate", "requires file evidence.txt"))
    assert invoke(repo, capsys, "check")[0] == 0
    write(repo, "AGENTS.md", HOST.replace("Always run", "Usually run"))
    status, report = invoke(repo, capsys, "check")
    assert (status, state(report, "gate")) == (1, "DETACHED")
    assert causes(report, "gate") == [{"state": "DETACHED", "reason": "STATEMENT_ABSENT"}]


def test_statement_matching_collapses_whitespace_and_keeps_markdown(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "AGENTS.md", HOST.replace(STATEMENT, "Always run the\n`gate`   before handoff."))
    claims(
        repo,
        claim(
            "gate", "requires file evidence.txt", statement="Always run the `gate` before handoff."
        ),
    )
    assert invoke(repo, capsys, "check")[0] == 0


def test_a_statement_in_another_section_is_detached(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    claims(repo, claim("gate", "requires file evidence.txt", host="AGENTS.md#other"))
    assert state(invoke(repo, capsys, "check")[1], "gate") == "DETACHED"


def test_a_missing_host_section_is_detached(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    claims(repo, claim("gate", "requires file evidence.txt", host="AGENTS.md#absent"))
    report = invoke(repo, capsys, "check")[1]
    assert causes(report, "gate") == [{"state": "DETACHED", "reason": "SECTION_MISSING"}]


@pytest.mark.parametrize(
    ("edge", "reason"),
    [
        ("requires file absent.txt", "MISSING"),
        ("pins file absent.txt", "MISSING"),
        ("requires heading docs/guide.md#absent", "MISSING"),
        ("requires lines evidence.txt#L1-L9", "MISSING"),
        ("requires key evidence.txt#/a", "UNSUPPORTED"),
        ("requires symbol evidence.txt::plan", "UNSUPPORTED"),
        ("requires symbol absent.py::plan", "MISSING"),
        ("requires skill core:absent", "MISSING"),
    ],
)
def test_an_unresolved_anchor_is_broken(
    repo: Path, capsys: pytest.CaptureFixture[str], edge: str, reason: str
) -> None:
    claims(repo, claim("gate", edge))
    status, report = invoke(repo, capsys, "check")
    assert (status, state(report, "gate")) == (1, "BROKEN")
    [cause] = causes(report, "gate")
    assert (cause["state"], cause["reason"]) == ("BROKEN", reason)


def test_every_cause_is_reported_and_detached_heads_them(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    claims(
        repo,
        claim(
            "base",
            "pins file evidence.txt",
            statement="Read the [guide](docs/guide.md) for details.",
        )
        + claim(
            "gate",
            "requires file absent.txt",
            "pins file evidence.txt",
            "depends-on claim base",
            statement="Never written.",
        ),
    )
    report = invoke(repo, capsys, "check")[1]
    assert state(report, "gate") == "DETACHED"
    assert [cause["state"] for cause in causes(report, "gate")] == [
        "DETACHED",
        "BROKEN",
        "STALE",
        "SUSPECT",
    ]


@pytest.mark.parametrize(
    ("present", "headline"),
    [
        ({"BROKEN", "STALE", "SUSPECT"}, "BROKEN"),
        ({"STALE", "SUSPECT"}, "STALE"),
        ({"SUSPECT"}, "SUSPECT"),
    ],
)
def test_headline_precedence(
    repo: Path, capsys: pytest.CaptureFixture[str], present: set[str], headline: str
) -> None:
    edges = [
        *(["requires file absent.txt"] if "BROKEN" in present else []),
        *(["pins file evidence.txt"] if "STALE" in present else []),
        "depends-on claim base",
    ]
    claims(
        repo,
        claim(
            "base",
            "pins file docs/guide.md",
            statement="Read the [guide](docs/guide.md) for details.",
        )
        + claim("gate", *edges),
    )
    assert state(invoke(repo, capsys, "check")[1], "gate") == headline


def test_suspect_propagates_through_depends_on_and_why_names_the_root(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = "Read the [guide](docs/guide.md) for details."
    claims(
        repo,
        claim("root", "pins file evidence.txt", statement=other)
        + claim("middle", "depends-on claim root")
        + claim(
            "leaf", "depends-on claim middle", statement="Unrelated prose.", host="AGENTS.md#other"
        ),
    )
    _ = invoke(repo, capsys, "confirm", "root")
    assert invoke(repo, capsys, "check")[0] == 0
    write(repo, "evidence.txt", "changed\n")
    report = invoke(repo, capsys, "check")[1]
    assert [state(report, name) for name in ("root", "middle", "leaf")] == [
        "STALE",
        "SUSPECT",
        "SUSPECT",
    ]
    assert causes(report, "leaf") == [
        {"state": "SUSPECT", "dependency": "middle", "dependencyState": "SUSPECT"}
    ]
    status, why = invoke(repo, capsys, "why", "leaf")
    assert (status, why["state"]) == (0, "SUSPECT")
    [root] = tables(why["roots"])
    assert (root["id"], root["state"], root["path"]) == (
        "root",
        "STALE",
        ["leaf", "middle", "root"],
    )


def test_pins_on_a_claim_follow_its_statement(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = "Read the [guide](docs/guide.md) for details."
    claims(
        repo,
        claim("base", "requires file evidence.txt", statement=other)
        + claim("gate", "pins claim base"),
    )
    _ = invoke(repo, capsys, "confirm", "gate")
    assert invoke(repo, capsys, "check")[0] == 0
    claims(
        repo,
        claim("base", "requires file evidence.txt", statement="Read the [guide](docs/guide.md)")
        + claim("gate", "pins claim base"),
    )
    assert state(invoke(repo, capsys, "check")[1], "gate") == "STALE"


# Input errors


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ('claim gate "unterminated\n  in AGENTS.md#rules\n', "SYNTAX"),
        ('claim gate "bad \\n escape"\n  in AGENTS.md#rules\n', "SYNTAX"),
        ('claim gate "No host."\n  pins file evidence.txt\n', "SYNTAX"),
        (claim("gate", "requires file ../outside.txt"), "SYNTAX"),
        (claim("gate", "depends-on file evidence.txt"), "SYNTAX"),
        (claim("gate", "requires lines evidence.txt#L3-L1"), "SYNTAX"),
        (claim("gate", "observes file evidence.txt"), "SYNTAX"),
        (claim("gate") + claim("gate"), "DUPLICATE_ID"),
        (claim("gate", "depends-on claim absent"), "UNKNOWN_CLAIM"),
        (claim("gate", "pins claim absent"), "UNKNOWN_CLAIM"),
        (claim("a", "depends-on claim b") + claim("b", "depends-on claim a"), "CYCLE"),
        (claim("gate", "depends-on claim gate"), "CYCLE"),
        (claim("gate", "pins function tools/gates.py"), "UNKNOWN_ANCHOR_KIND"),
    ],
)
def test_input_errors_stop_before_judging(
    repo: Path, capsys: pytest.CaptureFixture[str], text: str, kind: str
) -> None:
    claims(repo, text)
    status, report = invoke(repo, capsys, "check")
    assert status == 2
    assert kind in {error["kind"] for error in errors(report)}


def test_duplicate_ids_across_ledgers_name_both_locations(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    claims(repo, claim("gate"))
    claims(repo, "# Nested ledger\n" + claim("gate"), "docs/AGENTS.claims")
    [error] = errors(invoke(repo, capsys, "check")[1])
    assert error["kind"] == "DUPLICATE_ID"
    assert error["locations"] == [
        {"path": "AGENTS.claims", "line": 1},
        {"path": "docs/AGENTS.claims", "line": 2},
    ]


def test_a_malformed_lock_is_an_input_error(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    claims(repo, claim("gate", "pins file evidence.txt"))
    write(repo, "knowledge.lock", '{"schemaVersion": 1, "claims": {"gate": []}}')
    [error] = errors(invoke(repo, capsys, "check")[1])
    assert (error["kind"], error["path"]) == ("SYNTAX", "knowledge.lock")


def test_comments_escapes_and_fragments(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, "AGENTS.md", HOST.replace(STATEMENT, 'Say "#1 \\ done" now.'))
    claims(
        repo,
        "# A leading comment\n"
        'claim gate "Say \\"#1 \\\\ done\\" now."   # trailing comment\n'
        "  # an indented comment\n"
        "  in AGENTS.md#rules  # the host\n"
        "\n"
        "  requires heading docs/guide.md#steps\n",
    )
    status, report = invoke(repo, capsys, "check")
    assert (status, state(report, "gate")) == (0, "VALID")


# Lines


LINES: str = "".join(f"a{number}\n" for number in range(1, 11))


def lines_claim(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, "code.txt", LINES)
    claims(repo, claim("span", "pins lines code.txt#L4-L6"))
    assert invoke(repo, capsys, "confirm", "span")[0] == 0


def test_moved_lines_relocate_and_keep_the_attested_version(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lines_claim(repo, capsys)
    lock = (repo / "knowledge.lock").read_bytes()
    write(repo, "code.txt", "new1\nnew2\n" + LINES)
    status, report = invoke(repo, capsys, "check")
    assert (status, state(report, "span")) == (0, "VALID")
    assert verdicts(report)["span"]["relocations"] == [
        {"target": "lines code.txt#L4-L6", "start": 6, "end": 8}
    ]
    assert (repo / "knowledge.lock").read_bytes() == lock


def test_a_unique_exact_match_relocates_into_new_surroundings(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lines_claim(repo, capsys)
    write(repo, "code.txt", "a1\na2\na3\na7\na8\na9\na10\na4\na5\na6\n")
    report = invoke(repo, capsys, "check")[1]
    assert (state(report, "span"), verdicts(report)["span"]["relocations"]) == (
        "VALID",
        [{"target": "lines code.txt#L4-L6", "start": 8, "end": 10}],
    )


def test_edited_lines_inside_unchanged_context_are_stale(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lines_claim(repo, capsys)
    write(repo, "code.txt", LINES.replace("a5\n", "a5 changed\nextra\n"))
    report = invoke(repo, capsys, "check")[1]
    assert causes(report, "span") == [
        {"state": "STALE", "target": "lines code.txt#L4-L6", "reason": "CHANGED"}
    ]


def test_lines_without_a_unique_bracket_are_ambiguous(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lines_claim(repo, capsys)
    block = "a1\na2\na3\n{}\na7\na8\na9\n"
    write(repo, "code.txt", block.format("x") + block.format("y"))
    [cause] = causes(invoke(repo, capsys, "check")[1], "span")
    assert (cause["state"], cause["reason"]) == ("BROKEN", "AMBIGUOUS")


def test_lines_that_vanish_from_a_shrunken_file_are_broken(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lines_claim(repo, capsys)
    write(repo, "code.txt", "a1\na2\na3\n")
    [cause] = causes(invoke(repo, capsys, "check")[1], "span")
    assert (cause["state"], cause["reason"]) == ("BROKEN", "AMBIGUOUS")


def test_lines_split_only_at_newlines(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, "code.txt", "a1\na2\fstill a2\na3\n")
    claims(repo, claim("span", "pins lines code.txt#L3-L3"))
    _ = invoke(repo, capsys, "confirm", "span")
    write(repo, "code.txt", "a1\na2\fstill a2\na3 changed\n")
    assert state(invoke(repo, capsys, "check")[1], "span") == "STALE"


def test_lines_relocate_after_confirm_records_the_new_span(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lines_claim(repo, capsys)
    write(repo, "code.txt", "new\n" + LINES.replace("a5\n", "a5 changed\n"))
    assert invoke(repo, capsys, "confirm", "span")[0] == 0
    report = invoke(repo, capsys, "check")[1]
    assert (state(report, "span"), verdicts(report)["span"]["relocations"]) == ("VALID", [])


# Symbols

# Each source holds a pinned declaration `plan`, a sibling `other`, and a nested
# `inner` that is not top-level. `{body}` marks the text an edit to `plan` changes.
SYMBOL_SOURCES = {
    "gates.py": (
        "import os\n\n\n"
        "@cache\ndef plan() -> int:\n    return {body}\n\n\n"
        "def other() -> int:\n    def inner() -> int:\n        return 0\n    return 2\n"
    ),
    "suite.ts": (
        "import { x } from './x';\n\n"
        "export function plan(): number {\n  return {body};\n}\n\n"
        "export const other = () => { const inner = 0; return inner; };\n"
    ),
    "suite.mts": (
        "export async function plan(): Promise<number> {\n  return {body};\n}\n\n"
        "export class other {\n  inner(): number { return 2; }\n}\n"
    ),
    "tool.mjs": (
        "export const plan = () => {body};\n\n"
        "function other() {\n  function inner() { return 0; }\n  return inner();\n}\n"
    ),
    "tool.js": (
        "class plan {\n  run() { return {body}; }\n}\n\n"
        "let other = 2, spare = 3;\nfunction wrapper() { const inner = 1; return inner; }\n"
    ),
    "Build.kt": (
        "package demo\n\nimport demo.x\n\n"
        "fun plan(): Int = {body}\n\n"
        "class Other {\n    fun inner(): Int = 2\n}\n\n"
        "object other\n"
    ),
}


def symbol_claim(repo: Path, capsys: pytest.CaptureFixture[str], name: str) -> None:
    write(repo, f"src/{name}", SYMBOL_SOURCES[name].replace("{body}", "1"))
    claims(repo, claim("sym", f"pins symbol src/{name}::plan"))
    assert invoke(repo, capsys, "confirm", "sym")[0] == 0


@pytest.mark.parametrize("name", sorted(SYMBOL_SOURCES))
def test_a_symbol_pins_its_declaration_and_ignores_the_rest_of_the_file(
    repo: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    symbol_claim(repo, capsys, name)
    source = SYMBOL_SOURCES[name].replace("{body}", "1").replace("other", "another")
    comment = "# moved\n\n" if name.endswith(".py") else "// moved\n\n"
    write(repo, f"src/{name}", comment + source + "\n\n")
    assert state(invoke(repo, capsys, "check")[1], "sym") == "VALID"
    write(repo, f"src/{name}", SYMBOL_SOURCES[name].replace("{body}", "42"))
    report = invoke(repo, capsys, "check")[1]
    assert causes(report, "sym") == [
        {"state": "STALE", "target": f"symbol src/{name}::plan", "reason": "CHANGED"}
    ]


def test_a_python_symbol_survives_a_move_and_covers_its_decorators(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    symbol_claim(repo, capsys, "gates.py")
    source = SYMBOL_SOURCES["gates.py"].replace("{body}", "1")
    write(repo, "src/gates.py", "X = 1\n\n\n" + source)
    assert state(invoke(repo, capsys, "check")[1], "sym") == "VALID"
    write(repo, "src/gates.py", source.replace("@cache", "@lru_cache"))
    assert state(invoke(repo, capsys, "check")[1], "sym") == "STALE"


@pytest.mark.parametrize("name", sorted(SYMBOL_SOURCES))
def test_a_nested_or_absent_name_is_missing(
    repo: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    write(repo, f"src/{name}", SYMBOL_SOURCES[name].replace("{body}", "1"))
    claims(
        repo,
        claim("nested", f"requires symbol src/{name}::inner")
        + claim("absent", f"requires symbol src/{name}::absent"),
    )
    report = invoke(repo, capsys, "check")[1]
    for identifier in ("nested", "absent"):
        [cause] = causes(report, identifier)
        assert (cause["state"], cause["reason"]) == ("BROKEN", "MISSING")


@pytest.mark.parametrize(
    ("name", "source"),
    [
        ("dup.py", "def plan():\n    return 1\n\n\nplan = 2\n"),
        ("dup.ts", "export function plan(a: string): void;\nexport function plan(a: unknown) {}\n"),
        ("dup.js", "var plan = 1;\nvar plan = 2;\n"),
        ("Dup.kt", "fun plan(a: Int) = a\nfun plan(a: String) = a\n"),
    ],
)
def test_a_duplicate_top_level_name_is_ambiguous(
    repo: Path, capsys: pytest.CaptureFixture[str], name: str, source: str
) -> None:
    write(repo, f"src/{name}", source)
    claims(repo, claim("dup", f"requires symbol src/{name}::plan"))
    [cause] = causes(invoke(repo, capsys, "check")[1], "dup")
    assert (cause["state"], cause["reason"]) == ("BROKEN", "AMBIGUOUS")


@pytest.mark.parametrize("name", ["Amp.pkl", "build.gradle.kts", "page.tsx", "script.sh"])
def test_other_extensions_stay_unsupported(
    repo: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    write(repo, f"src/{name}", "plan = 1\n")
    claims(repo, claim("sym", f"requires symbol src/{name}::plan"))
    [cause] = causes(invoke(repo, capsys, "check")[1], "sym")
    assert (cause["state"], cause["reason"]) == ("BROKEN", "UNSUPPORTED")


def test_python_that_does_not_parse_is_unreadable(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "src/broken.py", "def plan(:\n")
    claims(repo, claim("sym", "requires symbol src/broken.py::plan"))
    [cause] = causes(invoke(repo, capsys, "check")[1], "sym")
    assert (cause["state"], cause["reason"]) == ("BROKEN", "UNREADABLE")


def test_impact_maps_a_symbol_to_its_file(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    symbol_claim(repo, capsys, "gates.py")
    status, report = invoke(repo, capsys, "impact", "src/gates.py")
    assert status == 0
    assert "sym" in json.dumps(report)


# Structured keys


SCRIPTS = {"test": "pytest", "lint": "ruff"}
PACKAGE = {"name": "demo", "version": "1.0.0", "scripts": SCRIPTS}


def test_key_pins_a_value_while_keys_pins_only_the_key_set(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "package.json", json.dumps(PACKAGE))
    claims(
        repo,
        claim("version", "pins key package.json#/version")
        + claim(
            "shape",
            "pins keys package.json#",
            "pins keys package.json#/scripts",
            statement="Read the [guide](docs/guide.md) for details.",
        ),
    )
    _ = invoke(repo, capsys, "confirm", "version", "shape")
    write(
        repo,
        "package.json",
        json.dumps(
            {**PACKAGE, "version": "1.0.1", "scripts": {"lint": "ruff check", "test": "pytest -q"}}
        ),
    )
    report = invoke(repo, capsys, "check")[1]
    assert (state(report, "version"), state(report, "shape")) == ("STALE", "VALID")
    write(
        repo,
        "package.json",
        json.dumps({**PACKAGE, "scripts": {**SCRIPTS, "docs": "mint"}}),
    )
    report = invoke(repo, capsys, "check")[1]
    assert (state(report, "version"), state(report, "shape")) == ("VALID", "STALE")


def test_key_ignores_formatting_and_order(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, "package.json", json.dumps(PACKAGE))
    claims(repo, claim("scripts", "pins key package.json#/scripts"))
    _ = invoke(repo, capsys, "confirm", "scripts")
    write(
        repo, "package.json", json.dumps({"scripts": {"lint": "ruff", "test": "pytest"}}, indent=4)
    )
    assert invoke(repo, capsys, "check")[0] == 0


@pytest.mark.parametrize(
    "case",
    [
        (
            "pyproject.toml",
            '[project]\nversion = "1"\n',
            '[project]\nversion = "2"\n',
            "/project/version",
        ),
        ("config.yaml", "service:\n  port: 80\n", "service:\n  port: 81\n", "/service/port"),
        ("config.yml", "when: 2024-01-01\n", "when: 2024-01-02\n", "/when"),
        ("data.json", '{"a/b": {"~": [1, 2]}}', '{"a/b": {"~": [1, 3]}}', "/a~1b/~0/1"),
        ("spaced.json", '{"a key": 1}', '{"a key": 2}', "/a%20key"),
    ],
)
def test_key_reads_json_toml_and_yaml_through_one_pointer(
    repo: Path, capsys: pytest.CaptureFixture[str], case: tuple[str, str, str, str]
) -> None:
    name, before, after, pointer = case
    write(repo, name, before)
    claims(repo, claim("value", f"pins key {name}#{pointer}"))
    assert invoke(repo, capsys, "confirm", "value")[0] == 0
    assert invoke(repo, capsys, "check")[0] == 0
    write(repo, name, after)
    assert state(invoke(repo, capsys, "check")[1], "value") == "STALE"


def test_keys_on_a_scalar_is_unsupported(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, "package.json", json.dumps(PACKAGE))
    claims(repo, claim("shape", "requires keys package.json#/version"))
    [cause] = causes(invoke(repo, capsys, "check")[1], "shape")
    assert cause["reason"] == "UNSUPPORTED"


def test_a_missing_pointer_is_broken(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, "package.json", json.dumps(PACKAGE))
    claims(repo, claim("value", "requires key package.json#/scripts/docs"))
    [cause] = causes(invoke(repo, capsys, "check")[1], "value")
    assert cause["reason"] == "MISSING"


# Headings and skills


@pytest.mark.parametrize(
    ("edit", "result"),
    [
        (("Fine print.", "Finer print."), "STALE"),
        (("Step one.", "Step two."), "STALE"),
        (("Closing words.", "Other words."), "VALID"),
    ],
)
def test_heading_covers_its_section_through_nested_headings(
    repo: Path, capsys: pytest.CaptureFixture[str], edit: tuple[str, str], result: str
) -> None:
    claims(repo, claim("steps", "pins heading docs/guide.md#steps"))
    _ = invoke(repo, capsys, "confirm", "steps")
    write(repo, "docs/guide.md", GUIDE.replace(*edit))
    assert state(invoke(repo, capsys, "check")[1], "steps") == result


def test_headings_after_frontmatter_cover_their_own_lines(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = "---\ntitle: Doc\nkind: guide\n---\n# Doc\nintro\n## Steps\nbody\n"
    write(repo, "docs/fronted.md", document)
    claims(repo, claim("steps", "pins heading docs/fronted.md#steps"))
    _ = invoke(repo, capsys, "confirm", "steps")
    write(repo, "docs/fronted.md", document.replace("intro", "outro"))
    assert state(invoke(repo, capsys, "check")[1], "steps") == "VALID"
    write(repo, "docs/fronted.md", document.replace("body", "changed"))
    assert state(invoke(repo, capsys, "check")[1], "steps") == "STALE"


def test_link_lines_count_frontmatter(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, "docs/page.md", "---\ntitle: Page\n---\n# Page\n\n[Gone](absent.md)\n")
    [finding] = tables(invoke(repo, capsys, "check")[1]["links"])
    assert finding["line"] == 6


def test_heading_slugs_follow_github(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(
        repo,
        "docs/guide.md",
        "# Guide\n\n## Run `uv`, then: check!\n\ntext\n\n## Twice\n\n## Twice\n",
    )
    claims(
        repo,
        claim(
            "slug",
            "requires heading docs/guide.md#run-uv-then-check",
            "requires heading docs/guide.md#twice-1",
        ),
    )
    assert invoke(repo, capsys, "check")[0] == 0


def plugin(repo: Path) -> None:
    write(
        repo,
        "source/plugins/core/plugin.json",
        json.dumps(
            {"name": "core", "skills": [{"type": "SKILL", "name": "tdd", "path": "skills/tdd"}]}
        ),
    )
    write(repo, "source/skills/tdd/SKILL.md", "---\nname: tdd\n---\n# TDD\n")


def test_skill_resolves_against_plugin_manifests(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    plugin(repo)
    claims(repo, claim("skill", "requires skill core:tdd", "pins skill core:tdd"))
    _ = invoke(repo, capsys, "confirm", "skill")
    assert invoke(repo, capsys, "check")[0] == 0
    write(repo, "source/skills/tdd/SKILL.md", "---\nname: tdd\n---\n# TDD, revised\n")
    assert state(invoke(repo, capsys, "check")[1], "skill") == "STALE"


def test_the_universe_decides_skill_resolution(repo: Path) -> None:
    plugin(repo)
    claims(repo, claim("skill", "requires skill core:tdd"))
    universe = ledger.default_universe(repo)
    assert isinstance(universe, ledger.Universe)
    narrowed = ledger.Universe(universe.tree, ledger.PluginSet(()))
    loaded = ledger.load(universe)
    assert isinstance(loaded, ledger.Loaded)
    assert ledger.judge(loaded, universe).verdicts[0].state is ledger.State.VALID
    assert ledger.judge(loaded, narrowed).verdicts[0].state is ledger.State.BROKEN


def test_resolve_answers_requires_in_any_universe(repo: Path) -> None:
    plugin(repo)
    universe = ledger.default_universe(repo)
    assert isinstance(universe, ledger.Universe)
    present = ledger.FileAnchor(ledger.RepoPath("docs/guide.md"))
    absent = ledger.FileAnchor(ledger.RepoPath("docs/gone.md"))
    skill = ledger.SkillAnchor("core", "tdd")
    assert isinstance(ledger.resolve(present, universe), ledger.Exists)
    assert isinstance(ledger.resolve(skill, universe), ledger.Exists)
    missing = ledger.resolve(absent, universe)
    assert isinstance(missing, ledger.Unresolved)
    assert missing.reason is ledger.BrokenReason.MISSING
    narrowed = ledger.Universe(universe.tree, ledger.PluginSet(()))
    assert isinstance(ledger.resolve(skill, narrowed), ledger.Unresolved)


# Implicit links and reachability


@pytest.mark.parametrize(
    ("page", "kind"),
    [
        ("[Gone](absent.md)\n", "MISSING_TARGET"),
        ("[Gone](guide.md#absent)\n", "MISSING_ANCHOR"),
        ("[Here](#absent)\n", "MISSING_ANCHOR"),
        ("[Out](../../outside.md)\n", "OUTSIDE_REPOSITORY"),
    ],
)
def test_each_broken_link_fails_check(
    repo: Path, capsys: pytest.CaptureFixture[str], page: str, kind: str
) -> None:
    write(repo, "docs/page.md", "# Page\n\n" + page)
    status, report = invoke(repo, capsys, "check")
    assert status == 1
    [finding] = tables(report["links"])
    assert (finding["kind"], finding["source"], finding["line"]) == (kind, "docs/page.md", 3)


def test_valid_links_pass_without_any_ledger(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(
        repo,
        "docs/page.md",
        "---\ntitle: Page\n---\n# Page\n\n[Guide](guide.md#steps) [Self](#page) [Dir](../docs/) "
        "[Root](/evidence.txt) [Web](https://example.com/x.md) [Mail](mailto:a@b.c)\n\n"
        "```md\n[Not a link](absent.md)\n```\n",
    )
    status, report = invoke(repo, capsys, "check")
    assert (status, report["links"], report["claims"]) == (0, [], {})


def test_generated_and_exempt_trees_are_not_link_checked(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(
        repo,
        ".gitattributes",
        "gen/** linguist-generated\ngen/kept.md -linguist-generated\nbundle/** -knowledge-links\n",
    )
    write(repo, "gen/page.md", "[Gone](absent.md)\n")
    write(repo, "bundle/page.md", "[Bundle root](/absent.md)\n")
    write(repo, "gen/kept.md", "[Gone](absent.md)\n")
    report = invoke(repo, capsys, "check")[1]
    assert [finding["source"] for finding in tables(report["links"])] == ["gen/kept.md"]


def test_an_unreachable_host_fails_check(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, "docs/island.md", "# Island\n\nIsolated fact.\n")
    claims(
        repo,
        claim(
            "island",
            "requires file evidence.txt",
            statement="Isolated fact.",
            host="docs/island.md#island",
        ),
    )
    status, report = invoke(repo, capsys, "check")
    assert (status, state(report, "island")) == (1, "VALID")
    assert report["unreachable"] == [{"host": "docs/island.md", "claims": ["island"]}]
    write(repo, "docs/guide.md", GUIDE + "\n[Island](island.md)\n")
    assert invoke(repo, capsys, "check")[0] == 0


# Commands


def test_confirm_refuses_detached_or_broken_claims_and_writes_nothing(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    claims(
        repo,
        claim("good", "pins file evidence.txt")
        + claim(
            "bad", "pins file absent.txt", statement="Read the [guide](docs/guide.md) for details."
        ),
    )
    status, report = invoke(repo, capsys, "confirm", "good", "bad")
    assert (status, report["type"]) == (1, "REFUSED")
    assert [refusal["id"] for refusal in tables(report["refusals"])] == ["bad"]
    assert not (repo / "knowledge.lock").exists()


def test_confirm_rejects_an_unknown_id(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    claims(repo, claim("gate"))
    status, report = invoke(repo, capsys, "confirm", "absent")
    assert status == 2
    assert [error["kind"] for error in errors(report)] == ["UNKNOWN_CLAIM"]


def test_confirm_prunes_entries_that_no_claim_pins(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = "Read the [guide](docs/guide.md) for details."
    claims(
        repo,
        claim("gate", "pins file evidence.txt")
        + claim("old", "pins file docs/guide.md", statement=other),
    )
    _ = invoke(repo, capsys, "confirm", "gate", "old")
    claims(repo, claim("gate", "pins file evidence.txt"))
    status, report = invoke(repo, capsys, "check")
    assert (status, report["orphans"]) == (0, [{"claim": "old", "target": "file docs/guide.md"}])
    _ = invoke(repo, capsys, "confirm", "gate")
    assert invoke(repo, capsys, "check")[1]["orphans"] == []
    assert list(json.loads((repo / "knowledge.lock").read_text())["claims"]) == ["gate"]


def test_retract_removes_the_claim_and_names_the_sentence(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = "Read the [guide](docs/guide.md) for details."
    claims(
        repo,
        "# Keep me\n"
        + claim("gate", "requires file evidence.txt")
        + "\n"
        + claim("other", statement=other),
    )
    status, report = invoke(repo, capsys, "retract", "gate")
    assert (status, report["claims"]) == (
        0,
        [
            {
                "id": "gate",
                "ledger": "AGENTS.claims",
                "host": SECTION,
                "statement": STATEMENT,
                "references": [],
            }
        ],
    )
    assert (repo / "AGENTS.claims").read_text() == "# Keep me\n" + claim("other", statement=other)


def test_retract_refuses_while_dependents_remain(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = "Read the [guide](docs/guide.md) for details."
    text = claim("base", statement=other) + claim("gate", "depends-on claim base")
    claims(repo, text)
    status, report = invoke(repo, capsys, "retract", "base")
    assert (status, report["refusals"]) == (1, [{"id": "base", "dependents": ["gate"]}])
    assert (repo / "AGENTS.claims").read_text() == text
    assert invoke(repo, capsys, "retract", "base", "gate")[0] == 0


def test_impact_maps_paths_to_claims_and_dependents(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = "Read the [guide](docs/guide.md) for details."
    claims(
        repo,
        claim("base", "pins heading docs/guide.md#steps", statement=other)
        + claim("gate", "depends-on claim base", "requires file evidence.txt"),
    )
    status, report = invoke(repo, capsys, "impact", "./docs/guide.md")
    assert status == 0
    assert report["claims"] == [
        {"id": "base", "relation": "pins", "target": "heading docs/guide.md#steps"}
    ]
    assert report["dependents"] == ["gate"]
    hosts = invoke(repo, capsys, "impact", "AGENTS.md", "docs")[1]
    assert {item["id"] for item in tables(hosts["claims"])} == {
        "base",
        "gate",
    }


def test_the_public_command_runs_from_another_directory(tmp_path: Path) -> None:
    root = repository(tmp_path / "project ; literal")
    claims(root, claim("gate", "requires file evidence.txt"))
    result = subprocess.run(
        [sys.executable, str(COMMAND), "--repo", str(root), "check"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "VALID" in result.stdout
    missing = subprocess.run(
        [sys.executable, str(COMMAND), "--repo", str(tmp_path / "absent"), "check", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert (missing.returncode, json.loads(missing.stdout)["type"]) == (2, "UNAVAILABLE")


# Claim references: hosts bound by id, mentions, and freshness in both directions

REFERENCE = "[run the gate first](../AGENTS.claims#gate)"
MENTION_GUIDE: str = GUIDE.replace("Closing words.", f"Closing words: {REFERENCE}.")


def mentions(document: Document) -> list[dict[str, object]]:
    return tables(document["mentions"])


def mention(document: Document, identifier: str) -> Mapping[str, object]:
    [found] = [item for item in mentions(document) if item["claim"] == identifier]
    return found


def lock_document(repo: Path) -> Mapping[str, object]:
    return table(json.loads((repo / "knowledge.lock").read_text()))


def bound_claim(repo: Path, statement: str = STATEMENT) -> None:
    """A claim whose host section paraphrases the statement and cites it by id."""
    write(repo, "docs/guide.md", GUIDE.replace("Step one.", f"Step one: {REFERENCE}."))
    claims(
        repo,
        claim("gate", "pins file evidence.txt", statement=statement, host="docs/guide.md#steps"),
    )


def test_a_reference_binds_a_paraphrased_host_once_reviewed(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bound_claim(repo)
    status, report = invoke(repo, capsys, "check")
    assert (status, state(report, "gate")) == (1, "STALE")
    assert {"state": "STALE", "binding": "docs/guide.md#steps", "reason": "UNREVIEWED"} in causes(
        report, "gate"
    )
    assert invoke(repo, capsys, "confirm", "gate")[0] == 0
    assert invoke(repo, capsys, "check")[0] == 0
    lock = lock_document(repo)
    assert lock["schemaVersion"] == 2
    review = table(table(lock["references"])["gate"])
    assert list(review) == ["docs/guide.md#steps"]


def test_rewording_a_bound_passage_is_stale_as_passage_changed(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bound_claim(repo)
    _ = invoke(repo, capsys, "confirm", "gate")
    write(repo, "docs/guide.md", GUIDE.replace("Step one.", f"First: {REFERENCE}."))
    status, report = invoke(repo, capsys, "check")
    assert (status, state(report, "gate")) == (1, "STALE")
    assert causes(report, "gate") == [
        {"state": "STALE", "binding": "docs/guide.md#steps", "reason": "PASSAGE_CHANGED"}
    ]


def test_a_new_statement_stales_a_reference_bound_host_instead_of_detaching_it(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bound_claim(repo)
    _ = invoke(repo, capsys, "confirm", "gate")
    bound_claim(repo, statement="Always run the gate twice before handoff.")
    report = invoke(repo, capsys, "check")[1]
    assert causes(report, "gate") == [
        {"state": "STALE", "binding": "docs/guide.md#steps", "reason": "STATEMENT_CHANGED"}
    ]


def test_a_reference_beside_the_verbatim_statement_still_needs_review(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "AGENTS.md", HOST.replace(STATEMENT, f"{STATEMENT} See [why](AGENTS.claims#gate)."))
    claims(repo, claim("gate", "requires file evidence.txt"))
    assert causes(invoke(repo, capsys, "check")[1], "gate") == [
        {"state": "STALE", "binding": SECTION, "reason": "UNREVIEWED"}
    ]


def test_verbatim_claims_need_no_review_and_a_schema_1_lock_still_reads(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    claims(repo, claim("gate", "pins file evidence.txt"))
    _ = invoke(repo, capsys, "confirm", "gate")
    current = lock_document(repo)
    assert current["references"] == {}
    legacy = {"schemaVersion": 1, "claims": current["claims"]}
    write(repo, "knowledge.lock", json.dumps(legacy))
    assert invoke(repo, capsys, "check")[0] == 0


def mentioned_claim(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, "docs/guide.md", MENTION_GUIDE)
    claims(repo, claim("gate", "pins file evidence.txt"))
    assert invoke(repo, capsys, "confirm", "gate")[0] == 0


def test_a_mention_is_judged_and_confirm_records_it(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "docs/guide.md", MENTION_GUIDE)
    claims(repo, claim("gate", "requires file evidence.txt"))
    status, report = invoke(repo, capsys, "check")
    assert (status, state(report, "gate")) == (1, "VALID")
    assert mention(report, "gate") == {
        "claim": "gate",
        "binding": "docs/guide.md#later",
        "state": "STALE",
        "causes": [{"state": "STALE", "binding": "docs/guide.md#later", "reason": "UNREVIEWED"}],
    }
    assert invoke(repo, capsys, "confirm", "gate")[0] == 0
    status, report = invoke(repo, capsys, "check")
    assert (status, mention(report, "gate")["state"]) == (0, "VALID")


def test_changed_evidence_stales_the_claim_and_suspects_its_mention(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mentioned_claim(repo, capsys)
    write(repo, "evidence.txt", "beta\n")
    report = invoke(repo, capsys, "check")[1]
    assert state(report, "gate") == "STALE"
    assert mention(report, "gate")["causes"] == [
        {"state": "SUSPECT", "dependency": "gate", "dependencyState": "STALE"}
    ]


def test_a_changed_statement_stales_a_reviewed_mention(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mentioned_claim(repo, capsys)
    revised = "Always run the full gate before handoff."
    write(repo, "AGENTS.md", HOST.replace(STATEMENT, revised))
    claims(repo, claim("gate", "pins file evidence.txt", statement=revised))
    report = invoke(repo, capsys, "check")[1]
    assert state(report, "gate") == "VALID"
    assert mention(report, "gate")["causes"] == [
        {"state": "STALE", "binding": "docs/guide.md#later", "reason": "STATEMENT_CHANGED"}
    ]


def test_a_removed_locked_mention_is_detached_until_confirmed(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mentioned_claim(repo, capsys)
    write(repo, "docs/guide.md", GUIDE)
    status, report = invoke(repo, capsys, "check")
    assert (status, mention(report, "gate")["causes"]) == (
        1,
        [{"state": "DETACHED", "reason": "REFERENCE_REMOVED"}],
    )
    _ = invoke(repo, capsys, "confirm", "gate")
    status, report = invoke(repo, capsys, "check")
    assert (status, mentions(report)) == (0, [])


def test_confirm_mention_records_only_that_page(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mentioned_claim(repo, capsys)
    write(repo, "evidence.txt", "beta\n")
    write(repo, "docs/guide.md", MENTION_GUIDE.replace("Closing words", "Last words"))
    assert mention(invoke(repo, capsys, "check")[1], "gate")["state"] == "STALE"
    status, report = invoke(repo, capsys, "confirm", "--mention", "docs/guide.md", "gate")
    assert (status, report["type"]) == (0, "CONFIRMED")
    report = invoke(repo, capsys, "check")[1]
    assert (state(report, "gate"), mention(report, "gate")["state"]) == ("STALE", "SUSPECT")


def test_confirm_mention_without_a_mention_is_an_input_error(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mentioned_claim(repo, capsys)
    status, report = invoke(repo, capsys, "confirm", "--mention", "AGENTS.md", "gate")
    assert status == 2
    assert [error["kind"] for error in errors(report)] == ["NO_MENTION"]


def test_references_in_one_section_share_one_binding(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    table = (
        "\n| Step | Rule |\n| --- | --- |\n"
        f"| One | {REFERENCE} |\n| Two | Nothing to cite. |\n| Three | {REFERENCE} again |\n"
    )
    write(repo, "docs/guide.md", GUIDE.replace("Closing words.\n", "Closing words.\n" + table))
    claims(repo, claim("gate", "pins file evidence.txt"))
    _ = invoke(repo, capsys, "confirm", "gate")
    assert [item["binding"] for item in mentions(invoke(repo, capsys, "check")[1])] == [
        "docs/guide.md#later"
    ]
    edited = GUIDE.replace(
        "Closing words.\n", "Closing words.\n" + table.replace("Nothing to cite", "Other row")
    )
    write(repo, "docs/guide.md", edited)
    assert mention(invoke(repo, capsys, "check")[1], "gate")["state"] == "VALID"
    write(repo, "docs/guide.md", edited.replace("again", "once more"))
    assert mention(invoke(repo, capsys, "check")[1], "gate")["causes"] == [
        {"state": "STALE", "binding": "docs/guide.md#later", "reason": "PASSAGE_CHANGED"}
    ]


@pytest.mark.parametrize(
    ("link", "kind"),
    [
        ("../AGENTS.claims#absent", "UNKNOWN_CLAIM"),
        ("../AGENTS.claims#Not-An-Id", "UNKNOWN_CLAIM"),
        ("nested/AGENTS.claims#gate", "UNKNOWN_SIDECAR"),
        ("other/AGENTS.claims#elsewhere", "UNKNOWN_CLAIM"),
    ],
)
def test_an_unresolved_claim_reference_is_an_input_error(
    repo: Path, capsys: pytest.CaptureFixture[str], link: str, kind: str
) -> None:
    write(repo, "docs/guide.md", GUIDE.replace("Closing words.", f"See [it]({link})."))
    claims(repo, claim("gate", "requires file evidence.txt"))
    other = claim(
        "elsewhere", statement="Read the [guide](docs/guide.md) for details.", host=SECTION
    )
    claims(repo, other, "docs/AGENTS.claims")
    write(repo, "docs/other/AGENTS.claims", "# No claims here.\n")
    status, report = invoke(repo, capsys, "check")
    assert status == 2
    [error] = errors(report)
    assert (error["kind"], error["path"], error["line"]) == (kind, "docs/guide.md", 13)


def test_a_link_to_a_sidecar_without_an_id_is_an_ordinary_link(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "docs/guide.md", GUIDE.replace("Closing words.", "See [claims](../AGENTS.claims)."))
    claims(repo, claim("gate", "requires file evidence.txt"))
    status, report = invoke(repo, capsys, "check")
    assert (status, mentions(report)) == (0, [])


def test_a_raw_evidence_link_beside_a_reference_is_a_duplicate(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mentioned_claim(repo, capsys)
    duplicated = MENTION_GUIDE.replace("Closing words:", "Closing [words](../evidence.txt):")
    write(repo, "docs/guide.md", duplicated)
    _ = invoke(repo, capsys, "confirm", "gate")
    status, report = invoke(repo, capsys, "check")
    assert status == 1
    assert report["duplicates"] == [
        {
            "kind": "DUPLICATE_REFERENCE",
            "claim": "gate",
            "source": "docs/guide.md",
            "line": 13,
            "target": "../evidence.txt",
        }
    ]


def test_a_verbatim_statement_may_link_its_own_evidence(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = "Read the [guide](docs/guide.md) for details."
    claims(repo, claim("guide", "requires heading docs/guide.md#steps", statement=other))
    status, report = invoke(repo, capsys, "check")
    assert (status, report["duplicates"]) == (0, [])


def test_a_host_review_without_a_reference_is_an_orphan(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "AGENTS.md", HOST.replace(STATEMENT, f"{STATEMENT} See [why](AGENTS.claims#gate)."))
    claims(repo, claim("gate", "requires file evidence.txt"))
    _ = invoke(repo, capsys, "confirm", "gate")
    write(repo, "AGENTS.md", HOST)
    status, report = invoke(repo, capsys, "check")
    assert (status, report["orphans"]) == (0, [{"claim": "gate", "target": f"reference {SECTION}"}])


def test_retract_names_the_references_to_remove(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "docs/guide.md", MENTION_GUIDE)
    claims(repo, claim("gate", "requires file evidence.txt"))
    status, report = invoke(repo, capsys, "retract", "gate")
    assert status == 0
    [retracted] = tables(report["claims"])
    assert retracted["references"] == [{"path": "docs/guide.md", "line": 13}]


def test_impact_lists_pages_that_reference_a_claim(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "docs/guide.md", MENTION_GUIDE)
    claims(repo, claim("gate", "requires file evidence.txt"))
    report = invoke(repo, capsys, "impact", "docs/guide.md")[1]
    assert report["claims"] == [
        {"id": "gate", "relation": "references", "target": "docs/guide.md#later"}
    ]


# The same rules on this repository's own claims: `release-patch-only` binds a paraphrase in
# docs/releases.md, and docs/developers/contribute.md mentions `version-owner`.

type Edit = tuple[str, str, str]

REAL_SCENARIOS: dict[str, tuple[tuple[Edit, ...], tuple[str, ...]]] = {
    "reworded passage": (
        (
            (
                "docs/releases.md",
                "Each Release Please version PR [",
                "Every Release Please version PR [",
            ),
        ),
        (
            "STALE    release-patch-only  docs/releases.md#release-slopsentral",
            "  reference docs/releases.md#release-slopsentral: passage changed",
        ),
    ),
    "changed evidence": (
        (("release-please-config.json", '"release-type": "node"', '"release-type": "simple"'),),
        (
            "STALE    version-owner  docs/releases.md#release-slopsentral",
            "  pins key release-please-config.json#/release-type: CHANGED",
            "SUSPECT  version-owner  mentioned in docs/developers/contribute.md#deliver-changes",
            "  depends-on claim version-owner (STALE)",
        ),
    ),
    "changed statement": (
        (
            (
                "docs/releases.md",
                "`package.json` owns that version.",
                "`package.json` owns the product version.",
            ),
            (
                "docs/AGENTS.claims",
                "`package.json` owns that version.",
                "`package.json` owns the product version.",
            ),
        ),
        (
            "VALID    version-owner  docs/releases.md#release-slopsentral",
            "STALE    version-owner  mentioned in docs/developers/contribute.md#deliver-changes",
            "  reference docs/developers/contribute.md#deliver-changes: statement changed",
        ),
    ),
    "duplicate evidence link": (
        (
            (
                "docs/developers/contribute.md",
                "Release Please proposes synchronized version changes.",
                "Release Please proposes synchronized version changes from "
                "[its configuration](../../release-please-config.json).",
            ),
        ),
        (
            "DUPLICATE_REFERENCE version-owner  docs/developers/contribute.md:",
            "../../release-please-config.json repeats the claim's evidence",
        ),
    ),
}


@pytest.fixture(scope="module")
def checkout(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A copy of this repository's authored files, as Git lists them, in a fresh repository."""
    target = tmp_path_factory.mktemp("checkout")
    listed = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        capture_output=True,
        check=True,
    ).stdout.decode()
    for name in filter(None, listed.split("\0")):
        source = ROOT / name
        if not source.is_file() and not source.is_symlink():
            continue
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        _ = shutil.copy2(source, target / name, follow_symlinks=False)
    _ = subprocess.run(["git", "init", "--quiet", str(target)], check=True)
    return target


def check_text(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    status = ledger.main(["--repo", str(root), "check"])
    return status, capsys.readouterr().out


def test_this_repository_is_valid(checkout: Path, capsys: pytest.CaptureFixture[str]) -> None:
    status, output = check_text(checkout, capsys)
    assert status == 0, output


@pytest.mark.parametrize("scenario", sorted(REAL_SCENARIOS))
def test_real_claims_report_each_freshness_cause(
    checkout: Path, capsys: pytest.CaptureFixture[str], scenario: str
) -> None:
    edits, expected = REAL_SCENARIOS[scenario]
    originals = {name: (checkout / name).read_text() for name, _, _ in edits}
    try:
        for name, old, new in edits:
            text = (checkout / name).read_text()
            assert text.count(old) == 1, f"{name} no longer holds {old!r}"
            _ = (checkout / name).write_text(text.replace(old, new))
        status, output = check_text(checkout, capsys)
    finally:
        for name, text in originals.items():
            _ = (checkout / name).write_text(text)
    assert status == 1
    for line in expected:
        assert line in output, output


# Projection for a documentation site


def loaded_universe(repo: Path) -> tuple[ledger.Loaded, ledger.Universe]:
    universe = ledger.default_universe(repo)
    assert isinstance(universe, ledger.Universe)
    loaded = ledger.load(universe)
    assert isinstance(loaded, ledger.Loaded)
    return loaded, universe


def test_projection_renders_statement_state_and_evidence_urls(repo: Path) -> None:
    plugin(repo)
    write(repo, "code.txt", LINES)
    write(repo, "package.json", json.dumps(PACKAGE))
    claims(
        repo,
        claim(
            "gate",
            "pins lines code.txt#L4-L6",
            "pins heading docs/guide.md#steps",
            "requires skill core:tdd",
            "requires key package.json#/version",
        ),
    )
    confirmed = ledger.confirm(repo, *loaded_universe(repo), (ledger.ClaimId("gate"),))
    assert isinstance(confirmed, ledger.Confirmed)
    write(repo, "code.txt", "new\n" + LINES)
    loaded, universe = loaded_universe(repo)
    site = ledger.SourceRevision("https://github.com/owner/repo", "abc123")
    projected = ledger.project(ledger.judge(loaded, universe), universe, site)
    gate = projected[ledger.ClaimId("gate")]
    assert (gate.statement, gate.state, gate.host) == (STATEMENT, ledger.State.VALID, SECTION)
    base = "https://github.com/owner/repo/blob/abc123/"
    assert [(item.relation, item.anchor, item.url) for item in gate.evidence] == [
        (ledger.Relation.PINS, "lines code.txt#L4-L6", base + "code.txt#L5-L7"),
        (ledger.Relation.PINS, "heading docs/guide.md#steps", base + "docs/guide.md#steps"),
        (ledger.Relation.REQUIRES, "skill core:tdd", base + "source/skills/tdd/SKILL.md"),
        (ledger.Relation.REQUIRES, "key package.json#/version", base + "package.json"),
    ]


# External link liveness, against a local server only

ROUTES: dict[str, tuple[int, str | None]] = {
    "/ok": (200, None),
    "/moved": (301, "/ok"),
    "/permanent": (308, "/moved"),
    "/temporary": (302, "/ok"),
    "/gone": (410, None),
    "/missing": (404, None),
    "/forbidden": (403, None),
    "/limited": (429, None),
    "/error": (503, None),
    "/moved-dead": (301, "/missing"),
}


class Handler(http.server.BaseHTTPRequestHandler):
    agents: ClassVar[list[str]] = []

    def answer(self) -> None:
        type(self).agents.append(self.headers.get("User-Agent", ""))
        path = self.path.partition("?")[0]
        if path == "/drop":
            # Close without a status line: the client sees a dropped connection.
            self.close_connection = True
            return
        if path == "/head-refused" and self.command == "HEAD":
            status, location = 405, None
        elif path == "/head-refused":
            status, location = 200, None
        else:
            status, location = ROUTES.get(path, (404, None))
        self.send_response(status)
        if location is not None:
            self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self) -> None:
        self.answer()

    def do_GET(self) -> None:
        self.answer()

    @override
    def log_message(self, format: str, *args: object) -> None:
        del format, args


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    for name in (
        "http_proxy",
        "https_proxy",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "all_proxy",
        "ALL_PROXY",
    ):
        monkeypatch.delenv(name, raising=False)
    running = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=running.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{running.server_address[1]}"
    running.shutdown()
    running.server_close()


@pytest.fixture
def no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    def skip(seconds: float) -> None:
        del seconds

    monkeypatch.setattr(ledger.clock, "sleep", skip)


@pytest.mark.parametrize(
    ("path", "outcome", "target"),
    [
        ("/ok", "LIVE", None),
        ("/temporary", "LIVE", None),
        ("/head-refused", "LIVE", None),
        ("/moved", "MOVED", "/ok"),
        ("/permanent", "MOVED", "/ok"),
        ("/gone", "DEAD", None),
        ("/missing", "DEAD", None),
        ("/moved-dead", "DEAD", None),
        ("/forbidden", "RESTRICTED", None),
        ("/limited", "RESTRICTED", None),
        ("/error", "UNREACHABLE", None),
    ],
)
def test_each_response_maps_to_one_liveness_outcome(
    server: str, path: str, outcome: str, target: str | None
) -> None:
    probe = ledger.probe(server + path, timeout=5.0)
    assert probe.outcome.value == outcome
    assert probe.target == (None if target is None else server + target)


def test_a_dropped_connection_is_unreachable(server: str) -> None:
    probe = ledger.probe(server + "/drop", timeout=5.0)
    assert probe.outcome is ledger.Liveness.UNREACHABLE


def test_links_dedupes_authored_external_links_and_fails_only_on_dead_or_repeated_unreachable(
    repo: Path, capsys: pytest.CaptureFixture[str], server: str, no_retry_wait: None
) -> None:
    del no_retry_wait
    write(
        repo,
        ".gitattributes",
        "gen/** linguist-generated\n",
    )
    write(
        repo,
        "docs/web.md",
        f"# Web\n\n[a]({server}/ok) [b]({server}/ok#part) [c]({server}/moved)\n\n"
        f"[d]({server}/forbidden) [local](guide.md) [mail](mailto:a@b.c)\n",
    )
    write(repo, "gen/web.md", f"[generated]({server}/gone)\n")
    Handler.agents.clear()
    status, report = invoke(repo, capsys, "links", "--external")
    assert (status, report["type"], report["ok"]) == (0, "LINKS", True)
    assert report["counts"] == {
        "LIVE": 1,
        "MOVED": 1,
        "DEAD": 0,
        "RESTRICTED": 1,
        "UNREACHABLE": 0,
    }
    found = tables(report["links"])
    assert [item["url"] for item in found] == [
        f"{server}/forbidden",
        f"{server}/moved",
        f"{server}/ok",
    ]
    assert found[2]["sources"] == [
        {"path": "docs/web.md", "line": 3},
        {"path": "docs/web.md", "line": 3},
    ]
    assert Handler.agents
    assert all("slopsentral" not in agent.lower() for agent in Handler.agents)
    write(repo, "docs/web.md", f"# Web\n\n[gone]({server}/gone)\n")
    assert invoke(repo, capsys, "links", "--external")[0] == 1
    write(repo, "docs/web.md", f"# Web\n\n[down]({server}/drop)\n")
    status, report = invoke(repo, capsys, "links", "--external")
    assert status == 1
    [down] = tables(report["links"])
    assert (down["outcome"], down["attempts"]) == ("UNREACHABLE", 2)


def test_links_requires_external(repo: Path) -> None:
    with pytest.raises(SystemExit):
        _ = ledger.main(["--repo", str(repo), "links"])


def test_check_never_opens_a_connection(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_: object, **__: object) -> None:
        message = "check must not use the network"
        raise AssertionError(message)

    monkeypatch.setattr(socket, "create_connection", refuse)
    write(repo, "docs/web.md", "# Web\n\n[a](https://example.com/x)\n")
    assert invoke(repo, capsys, "check")[0] == 0


# Navigation

NAVIGATED = """\
---
title: Reports
---
Applies to every report.

# Build reports

Use the selected workspace.

## Export

Choose the destination first.

```sh
# not a heading
```

### Format

Choose CSV for a spreadsheet.

## Export

Second export.
"""


def addresses(document: Document) -> list[object]:
    return [item["address"] for item in tables(document["sections"])]


def test_outline_lists_each_heading_with_its_lines_and_read_size(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "docs/reports.md", NAVIGATED)
    status, document = invoke(repo, capsys, "outline", "docs/reports.md")
    assert status == 0
    assert document["type"] == "OUTLINE"
    assert [
        (item["address"], item["level"], item["start"], item["end"])
        for item in tables(document["sections"])
    ] == [
        ("docs/reports.md#build-reports", 1, 6, 24),
        ("docs/reports.md#export", 2, 10, 20),
        ("docs/reports.md#format", 3, 18, 20),
        ("docs/reports.md#export-1", 2, 22, 24),
    ]
    for item in tables(document["sections"]):
        text = invoke(repo, capsys, "read", str(item["address"]))[1]["text"]
        assert item["bytes"] == len(str(text).encode())


def test_outline_of_a_section_lists_only_its_branch(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "docs/reports.md", NAVIGATED)
    document = invoke(repo, capsys, "outline", "./docs/reports.md#export")[1]
    assert addresses(document) == ["docs/reports.md#export", "docs/reports.md#format"]


def test_outline_of_a_page_without_headings_is_empty(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "docs/plain.md", "Only prose.\n")
    assert invoke(repo, capsys, "outline", "docs/plain.md") == (
        0,
        {"type": "OUTLINE", "path": "docs/plain.md", "sections": []},
    )
    assert ledger.main(["--repo", str(repo), "outline", "docs/plain.md"]) == 0
    assert capsys.readouterr().out == "docs/plain.md has no headings\n"


def test_read_keeps_parent_introductions_and_names_omitted_subsections(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "docs/reports.md", NAVIGATED)
    status, document = invoke(repo, capsys, "read", "docs/reports.md#export")
    assert status == 0
    assert document["text"] == (
        "Applies to every report.\n\n# Build reports\n\nUse the selected workspace.\n\n"
        "## Export\n\nChoose the destination first.\n\n```sh\n# not a heading\n```\n"
    )
    assert document["subsections"] == ["docs/reports.md#format"]
    nested = invoke(repo, capsys, "read", "docs/reports.md#format")[1]
    assert "Choose the destination first." in str(nested["text"])
    assert "Second export." not in str(nested["text"])
    assert nested["subsections"] == []


def test_a_skipped_heading_level_does_not_hide_a_subsection(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "docs/levels.md", "# A\n### Deep\n#### Deeper\n## Next\n### Below\n# B\n## Other\n")
    document = invoke(repo, capsys, "read", "docs/levels.md#a")[1]
    assert document["subsections"] == ["docs/levels.md#deep", "docs/levels.md#next"]


def test_a_large_read_returns_the_whole_section_and_says_so(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fixed = len(b"# A\n\n\n")
    for size, large in ((ledger.LARGE_READ_BYTES, False), (ledger.LARGE_READ_BYTES + 1, True)):
        body = "x" * (size - fixed)
        write(repo, "docs/large.md", f"# A\n\n{body}\n")
        status, document = invoke(repo, capsys, "read", "docs/large.md#a")
        assert status == 0
        assert (document["bytes"], document["large"]) == (size, large)
        assert body in str(document["text"])
        for command in ("read", "outline"):
            assert ledger.main(["--repo", str(repo), command, "docs/large.md#a"]) == 0
            assert ("large" in capsys.readouterr().out.splitlines()[0].split()) == large


@pytest.mark.parametrize(
    ("command", "address", "reason"),
    [
        ("read", "docs/guide.md", "INVALID"),
        ("read", "docs/guide.md#", "INVALID"),
        ("outline", "../outside.md", "INVALID"),
        ("outline", "docs/absent.md", "MISSING"),
        ("read", "docs/guide.md#absent", "MISSING"),
        ("outline", "docs/guide.md#absent", "MISSING"),
        ("outline", "evidence.txt", "UNSUPPORTED"),
        ("outline", "docs/binary.md", "UNREADABLE"),
    ],
)
def test_an_address_that_names_no_section_fails(
    repo: Path, capsys: pytest.CaptureFixture[str], command: str, address: str, reason: str
) -> None:
    _ = (repo / "docs/binary.md").write_bytes(b"# \xff\n")
    status, document = invoke(repo, capsys, command, address)
    assert status == 2
    assert (document["type"], document["address"], document["reason"]) == (
        "UNADDRESSED",
        address,
        reason,
    )


def test_navigation_does_not_need_valid_ledgers(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    claims(repo, "not a ledger\n")
    write(repo, "source/plugins/a/plugin.json", "{")
    assert invoke(repo, capsys, "outline", "AGENTS.md")[0] == 0
    assert invoke(repo, capsys, "read", "AGENTS.md#rules")[0] == 0
