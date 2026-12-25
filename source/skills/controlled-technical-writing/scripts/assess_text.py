#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["jsonschema==4.26.0", "markdown-it-py==4.0.0"]
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Assess English prose with one pinned Vale policy and the canonical glossary."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NotRequired, TypedDict, TypeGuard, assert_never

from check_glossary import Entry, check
from glossary_json import (
    Glossary,
    in_scope,
    load_glossary,
    vale_rules,
)
from glossary_json import (
    Rejected as GlossaryRejected,
)
from install_vale import Failure as InstallFailure
from install_vale import load_bundle
from markdown_it import MarkdownIt

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from install_vale import _VerifiedBundle as VerifiedBundle


SKILL = Path(__file__).resolve().parents[1]
POLICY = SKILL / "assets/vale"
VERSION = "3.24.0"
# Vale rounds the grade to two decimals, so two correct results can differ by one step.
GRADE_TOLERANCE = 0.011
MAX_MESSAGE_LENGTH = 2000


class Failure(Enum):
    INVALID_INPUT = "INVALID_INPUT"
    INVALID_GLOSSARY = "INVALID_GLOSSARY"
    POLICY_DRIFT = "POLICY_DRIFT"
    POLICY_OVERRIDE = "POLICY_OVERRIDE"
    VALE_UNAVAILABLE = "VALE_UNAVAILABLE"
    VALE_VERSION_MISMATCH = "VALE_VERSION_MISMATCH"
    VALE_FAILED = "VALE_FAILED"
    INVALID_VALE_OUTPUT = "INVALID_VALE_OUTPUT"
    NO_PROSE = "NO_PROSE"


class Stage(Enum):
    INPUT = "INPUT"
    GLOSSARY = "GLOSSARY"
    POLICY = "POLICY"
    VERSION = "VERSION"
    METRICS = "METRICS"
    LINT = "LINT"
    WORKSPACE = "WORKSPACE"


class MetricsReport(TypedDict):
    words: int
    sentences: int
    estimatedSyllables: int
    wordsPerSentence: float
    fleschKincaidGrade: float


class Finding(TypedDict):
    type: Literal["FINDING"]
    tier: str
    rule: str
    line: int
    span: list[int]
    message: str


class DocumentAssessment(TypedDict):
    type: Literal["DOCUMENT_ASSESSMENT"]
    path: str
    sourceSha256: str
    findings: list[Finding]
    terminology: dict[str, str]
    metrics: NotRequired[MetricsReport]


class Assessment(TypedDict):
    type: Literal["ASSESSED", "INCOMPLETE"]
    schemaVersion: int
    engine: dict[str, str]
    glossary: dict[str, str | int]
    comprehension: dict[str, str]
    documents: list[DocumentAssessment]


@dataclass(frozen=True)
class Rejected:
    failure: Failure
    stage: Stage

    def report(self) -> dict[str, object]:
        return {
            "type": "REJECTED",
            "schemaVersion": 2,
            "failure": {"type": self.failure.value, "stage": self.stage.value},
        }


@dataclass(frozen=True)
class Metrics:
    words: int
    sentences: int
    syllables: int
    grade: float

    def report(self) -> MetricsReport:
        return {
            "words": self.words,
            "sentences": self.sentences,
            "estimatedSyllables": self.syllables,
            "wordsPerSentence": round(self.words / self.sentences, 2),
            "fleschKincaidGrade": self.grade,
        }


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    # Every value comes from `json.loads`, so its keys are strings.
    return isinstance(value, dict)


def is_array(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def integers(values: Sequence[object], minimum: int) -> list[int] | None:
    """Return the values when each is an integer of at least `minimum`. JSON `true` is not one."""
    found = [value for value in values if type(value) is int and value >= minimum]
    return found if len(found) == len(values) else None


def consistent_grade(grade: object, words: int, sentences: int, syllables: int) -> float | None:
    """Return Vale's grade when an independent use of the published formula agrees with it."""
    if isinstance(grade, bool) or not isinstance(grade, (int, float)):
        return None
    try:
        finite = math.isfinite(grade)
        expected = round(0.39 * words / sentences + 11.8 * syllables / words - 15.59, 2)
    except OverflowError:
        return None
    return grade if finite and abs(grade - expected) <= GRADE_TOLERANCE else None


def parse_metrics(payload: object) -> Metrics | Rejected:
    if not is_object(payload):
        return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.METRICS)
    if payload == {}:
        return Rejected(Failure.NO_PROSE, Stage.METRICS)
    counts = integers([payload.get(key) for key in ("words", "sentences", "syllables")], 0)
    if counts is None:
        return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.METRICS)
    words, sentences, syllables = counts
    if not words or not sentences:
        return Rejected(Failure.NO_PROSE, Stage.METRICS)
    grade = consistent_grade(payload.get("flesch_kincaid"), words, sentences, syllables)
    if grade is None:
        return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.METRICS)
    return Metrics(words, sentences, syllables, grade)


@dataclass(frozen=True)
class Vale:
    """The pinned executable, without the user's Vale settings."""

    binary: str
    environment: Mapping[str, str]

    def run(self, arguments: Sequence[str], stage: Stage) -> str | Rejected:
        try:
            result = subprocess.run(
                [self.binary, "--no-global", *arguments],
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="strict",
                env=self.environment,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired, UnicodeError):
            return Rejected(Failure.VALE_FAILED, stage)
        if result.returncode != 0:
            return Rejected(Failure.VALE_FAILED, stage)
        return result.stdout


def find_vale(binary: str) -> Vale | Rejected:
    resolved = shutil.which(binary)
    if resolved is None:
        return Rejected(Failure.VALE_UNAVAILABLE, Stage.VERSION)
    environment = {key: value for key, value in os.environ.items() if not key.startswith("VALE_")}
    vale = Vale(resolved, environment)
    version = vale.run(["--version"], Stage.VERSION)
    if isinstance(version, Rejected):
        return version
    if version.strip() != "vale version " + VERSION:
        return Rejected(Failure.VALE_VERSION_MISMATCH, Stage.VERSION)
    return vale


def read_json(text: str, stage: Stage) -> object | Rejected:
    def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                msg = "Duplicate JSON field"
                raise ValueError(msg)
            result[key] = value
        return result

    def reject_constant(_value: str) -> object:
        msg = "Nonfinite JSON number"
        raise ValueError(msg)

    try:
        return json.loads(text, object_pairs_hook=unique_object, parse_constant=reject_constant)
    except (ValueError, TypeError):
        return Rejected(Failure.INVALID_VALE_OUTPUT, stage)


def verify_policy() -> VerifiedBundle | Rejected:
    bundle = load_bundle(POLICY)
    if isinstance(bundle, InstallFailure):
        return Rejected(Failure.POLICY_DRIFT, Stage.POLICY)
    return bundle


def glossary_rules(entries: Mapping[str, Entry]) -> str:
    swaps: dict[str, str] = {}
    for term, entry in entries.items():
        swaps[re.escape(term)] = term
        for synonym in entry["synonyms"] or []:
            swaps[re.escape(synonym)] = term
    # JSON flow mappings are valid YAML and preserve literal, argument-safe terms.
    return (
        "extends: substitution\nlevel: error\nignorecase: true\n"
        "action:\n  name: replace\n"
        "message: \"Use the canonical spelling '%s' instead of '%s', or clarify its meaning.\"\n"
        "swap: " + json.dumps(swaps, ensure_ascii=True) + "\n"
    )


class Tier(Enum):
    """BLOCKING fails a changed line in CI. ADVISORY is shown only to the author."""

    BLOCKING = "BLOCKING"
    ADVISORY = "ADVISORY"


# The one rule-to-tier table. Each tier has exactly one Vale level, and no rule uses `warning`.
LEVELS = {Tier.BLOCKING: "error", Tier.ADVISORY: "suggestion"}
TIERS = {
    "Slopsentral.Diction": Tier.BLOCKING,
    "Slopsentral.Repetition": Tier.BLOCKING,
    "Slopsentral.GlossaryMarker": Tier.BLOCKING,
    "Slopsentral.Terminology": Tier.BLOCKING,
    "Slopsentral.Chatbot": Tier.ADVISORY,
    "Slopsentral.Modals": Tier.ADVISORY,
    "Slopsentral.Vocabulary": Tier.ADVISORY,
    "Slopsentral.Framing": Tier.ADVISORY,
    "Slopsentral.Trailing": Tier.ADVISORY,
    "Slopsentral.TerminologyReview": Tier.ADVISORY,
}
# Generated from the glossary for each run; every other rule is a bundled file.
GENERATED_RULES = frozenset({"Slopsentral.Terminology", "Slopsentral.TerminologyReview"})


COMMENT_START = re.compile(r"<!--|<!|\{\s*/\*")
COMMENT_PREFIX = re.compile(r"[\sA-Za-z0-9&#;]+")
CONTROL_BODY = re.compile(
    r"^vale\s+(?:on\b|off\b|styles?\s*=|.+?=\s*(?:yes|no|on|off)\b)", re.IGNORECASE | re.DOTALL
)


def control_offsets(text: str) -> Iterator[int]:
    for opener in COMMENT_START.finditer(text):
        prefix = COMMENT_PREFIX.match(text, opener.end())
        if prefix is None or not html.unescape(prefix[0]).lstrip().lower().startswith("vale"):
            continue
        closer = {"<!--": "-->", "<!": ">"}.get(opener[0], "*/")
        end = text.find(closer, opener.end())
        body = html.unescape(text[opener.end() : end if end >= 0 else len(text)]).strip()
        if CONTROL_BODY.match(body):
            yield opener.start()


def lint_input(text: str, suffix: str) -> str | Rejected:
    """Keep offsets stable and make controls in quoted fences inert for the native parser."""
    offsets = tuple(control_offsets(text))
    if not offsets:
        return text
    quoted_lines: set[int] = set()
    if suffix in (".md", ".mdx"):
        for token in MarkdownIt().parse(text):
            if token.type == "fence" and token.map is not None:
                start, end = token.map
                quoted_lines.update(range(start + 1, end))
    chars = list(text)
    previous = line = 0
    for offset in offsets:
        line += text.count("\n", previous, offset)
        if line not in quoted_lines:
            return Rejected(Failure.POLICY_OVERRIDE, Stage.INPUT)
        chars[offset] = "x"
        previous = offset
    return "".join(chars)


def parse_alert(alert: object) -> Finding | Rejected:
    if not is_object(alert):
        return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.LINT)
    rule, line, raw_span = alert.get("Check"), alert.get("Line"), alert.get("Span")
    if not isinstance(rule, str) or rule not in TIERS or type(line) is not int or line < 1:
        return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.LINT)
    match integers(raw_span, 1) if is_array(raw_span) else None:
        case [start, end] if start <= end:
            span = [start, end]
        case _:
            return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.LINT)
    tier = TIERS[rule]
    if alert.get("Severity") != LEVELS[tier]:
        return Rejected(Failure.POLICY_DRIFT, Stage.LINT)
    message = alert.get("Message")
    if not isinstance(message, str) or not 0 < len(message) <= MAX_MESSAGE_LENGTH:
        return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.LINT)
    return {
        "type": "FINDING",
        "tier": tier.value,
        "rule": rule,
        "line": line,
        "span": span,
        "message": message,
    }


def parse_findings(payload: object, expected_path: str) -> list[Finding] | Rejected:
    if not is_object(payload):
        return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.LINT)
    if payload == {}:
        return []
    alerts = payload.get(expected_path)
    if set(payload) != {expected_path} or not is_array(alerts):
        return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.LINT)
    findings: list[Finding] = []
    for alert in alerts:
        finding = parse_alert(alert)
        if isinstance(finding, Rejected):
            return finding
        findings.append(finding)
    return sorted(findings, key=lambda item: (item["line"], item["span"], item["rule"]))


@dataclass(frozen=True)
class NoGlossary:
    def report(self) -> dict[str, str | int]:
        return {"type": "NOT_PROVIDED"}


@dataclass(frozen=True)
class MarkdownGlossary:
    """Its terms apply to every document."""

    entries: Mapping[str, Entry]
    sha256: str

    def report(self) -> dict[str, str | int]:
        return {"type": "CHECKED", "entries": len(self.entries), "sourceSha256": self.sha256}


@dataclass(frozen=True)
class ScopedGlossary:
    """Its terms apply only to the documents in its scope."""

    glossary: Glossary
    root: Path
    sha256: str

    def report(self) -> dict[str, str | int]:
        return {
            "type": "CHECKED",
            "entries": len(self.glossary.entries),
            "sourceSha256": self.sha256,
        }


type Terms = NoGlossary | MarkdownGlossary | ScopedGlossary


def read_terms(path: Path, workspace: Path) -> Terms | Rejected:
    """Freeze the glossary in the workspace, then parse the frozen bytes."""
    structured = path.suffix.lower() == ".json"
    frozen = workspace / ("glossary.json" if structured else "GLOSSARY.md")
    try:
        contents = path.read_bytes()
        _ = contents.decode("utf-8", errors="strict")
        _ = frozen.write_bytes(contents)
        digest = hashlib.sha256(contents).hexdigest()
        if structured:
            glossary = load_glossary(frozen)
            if isinstance(glossary, GlossaryRejected):
                return Rejected(Failure.INVALID_GLOSSARY, Stage.GLOSSARY)
            root = (path.parent / glossary.scope.root).resolve()
            return ScopedGlossary(glossary, root, digest)
        entries, errors = check(frozen, [])
    except (OSError, UnicodeError):
        return Rejected(Failure.INVALID_GLOSSARY, Stage.GLOSSARY)
    if errors:
        return Rejected(Failure.INVALID_GLOSSARY, Stage.GLOSSARY)
    return MarkdownGlossary(entries, digest)


@dataclass(frozen=True)
class Workspace:
    """A temporary copy of the policy. Vale reads only this directory."""

    root: Path
    vale: Vale
    terms: Terms

    def write_policy(self, bundle: VerifiedBundle) -> None:
        for resource in bundle.files:
            target = self.root / resource.relative
            target.parent.mkdir(parents=True, exist_ok=True)
            _ = target.write_bytes(resource.contents)
        _ = (self.root / ".vale.ini").write_bytes(bundle.cli_config)

    def select_terms(self, document: Path) -> str:
        """Write the terminology rules for one document, and return their state."""
        styles = self.root / "styles/Slopsentral"
        match self.terms:
            case NoGlossary():
                return "NOT_PROVIDED"
            case MarkdownGlossary(entries):
                _ = (styles / "Terminology.yml").write_text(
                    glossary_rules(entries), encoding="utf-8"
                )
                return "IN_SCOPE"
            case ScopedGlossary(glossary, root):
                for name in ("Terminology.yml", "TerminologyReview.yml"):
                    (styles / name).unlink(missing_ok=True)
                if not in_scope(glossary, document.resolve(), root):
                    return "OUT_OF_SCOPE"
                for name, content in vale_rules(glossary):
                    _ = (styles / name).write_text(content, encoding="utf-8")
                return "IN_SCOPE"
        assert_never(self.terms)

    def freeze(self, document: Path, text: str) -> Path:
        """Write the input once; metrics and findings must assess the same bytes."""
        resolved = document.resolve()
        scope = [self.terms.root] if isinstance(self.terms, ScopedGlossary) else []
        location = next(
            (parent for parent in (*scope, Path.cwd()) if resolved.is_relative_to(parent)),
            resolved.anchor,
        )
        relative = resolved.relative_to(location).with_suffix(document.suffix.lower())
        snapshot = self.root / "documents" / relative
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        _ = snapshot.write_bytes(text.encode("utf-8"))
        return snapshot

    def query(self, arguments: Sequence[str], stage: Stage) -> object | Rejected:
        raw = self.vale.run(["--config", str(self.root / ".vale.ini"), *arguments], stage)
        return raw if isinstance(raw, Rejected) else read_json(raw, stage)

    def metrics(self, snapshot: Path) -> Metrics | Rejected:
        payload = self.query(["ls-metrics", str(snapshot)], Stage.METRICS)
        return payload if isinstance(payload, Rejected) else parse_metrics(payload)

    def findings(self, snapshot: Path) -> list[Finding] | Rejected:
        payload = self.query(["--output=JSON", "--no-exit", str(snapshot)], Stage.LINT)
        if isinstance(payload, Rejected):
            return payload
        return parse_findings(payload, str(snapshot))


def read_document(path: Path) -> str | Rejected:
    try:
        if not path.is_file() or path.suffix.lower() not in (".md", ".mdx", ".txt"):
            return Rejected(Failure.INVALID_INPUT, Stage.INPUT)
        return path.read_bytes().decode("utf-8", errors="strict")
    except (OSError, UnicodeError):
        return Rejected(Failure.INVALID_INPUT, Stage.INPUT)


def assess_document(workspace: Workspace, path: Path) -> DocumentAssessment | Rejected:
    text = read_document(path)
    if isinstance(text, Rejected):
        return text
    lint_text = lint_input(text, path.suffix.lower())
    if isinstance(lint_text, Rejected):
        return lint_text
    terminology = workspace.select_terms(path)
    snapshot = workspace.freeze(path, lint_text)
    metrics = workspace.metrics(snapshot)
    # Vale's metrics skip headings and table cells, which lint still reads.
    if isinstance(metrics, Rejected) and metrics.failure is not Failure.NO_PROSE:
        return metrics
    findings = workspace.findings(snapshot)
    if isinstance(findings, Rejected):
        return findings
    if isinstance(metrics, Rejected) and not findings:
        return metrics
    document: DocumentAssessment = {
        "type": "DOCUMENT_ASSESSMENT",
        "path": str(path),
        "sourceSha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "findings": findings,
        "terminology": {"type": terminology},
    }
    if not isinstance(metrics, Rejected):
        document["metrics"] = metrics.report()
    return document


def assess(paths: Sequence[Path], glossary: Path | None, binary: str) -> Assessment | Rejected:
    policy_bundle = verify_policy()
    if isinstance(policy_bundle, Rejected):
        return policy_bundle
    vale = find_vale(binary)
    if isinstance(vale, Rejected):
        return vale
    documents: list[DocumentAssessment] = []
    with tempfile.TemporaryDirectory(prefix="text-assessment-") as directory:
        root = Path(directory)
        terms = NoGlossary() if glossary is None else read_terms(glossary, root)
        if isinstance(terms, Rejected):
            return terms
        workspace = Workspace(root, vale, terms)
        workspace.write_policy(policy_bundle)
        for path in paths:
            document = assess_document(workspace, path)
            if isinstance(document, Rejected):
                return document
            documents.append(document)
    return {
        "type": "INCOMPLETE" if isinstance(terms, NoGlossary) else "ASSESSED",
        "schemaVersion": 2,
        "engine": {
            "type": "VALE",
            "version": VERSION,
            "policySha256": policy_bundle.policy_sha256,
        },
        "glossary": terms.report(),
        "comprehension": {"type": "NOT_ASSESSED"},
        "documents": documents,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--vale-bin", default="vale", help="Vale 3.24.0 executable")
    _ = parser.add_argument("--glossary", type=Path, help="Canonical repository glossary")
    _ = parser.add_argument("documents", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        result = assess(args.documents, args.glossary, args.vale_bin)
    except OSError:
        result = Rejected(Failure.VALE_FAILED, Stage.WORKSPACE)
    report: dict[str, object] | Assessment
    if isinstance(result, Rejected):
        report, code = result.report(), 2
    else:
        report = result
        code = (
            2
            if result["type"] == "INCOMPLETE"
            else 1
            if any(
                finding["tier"] == Tier.BLOCKING.value
                for document in result["documents"]
                for finding in document["findings"]
            )
            else 0
        )
    print(json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2, allow_nan=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
