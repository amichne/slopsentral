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
from typing import TYPE_CHECKING, Any, Literal, NotRequired, TypedDict, TypeGuard

from markdown_it import MarkdownIt

from check_glossary import Entry, check
from install_vale import Failure as InstallFailure, load_bundle
from glossary_json import (
    Glossary,
    Rejected as GlossaryRejected,
    in_scope,
    load_glossary,
    vale_rules,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from install_vale import _VerifiedBundle as VerifiedBundle


SKILL = Path(__file__).resolve().parents[1]
POLICY = SKILL / "assets/vale"
VERSION = "3.24.0"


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
    glossary: dict[str, str | int | None]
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
    grade = payload.get("flesch_kincaid")
    if isinstance(grade, bool) or not isinstance(grade, (int, float)):
        return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.METRICS)
    try:
        if not math.isfinite(grade):
            return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.METRICS)
        # Independently check the published formula against Vale's estimate.
        expected = round(0.39 * words / sentences + 11.8 * syllables / words - 15.59, 2)
    except OverflowError:
        return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.METRICS)
    if abs(grade - expected) > 0.011:
        return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.METRICS)
    return Metrics(words, sentences, syllables, grade)


def run_vale(
    binary: str, arguments: Sequence[str], environment: Mapping[str, str], stage: Stage
) -> str | Rejected:
    try:
        result = subprocess.run(
            [binary, "--no-global", *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="strict",
            env=environment,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        return Rejected(Failure.VALE_FAILED, stage)
    if result.returncode != 0:
        return Rejected(Failure.VALE_FAILED, stage)
    return result.stdout


def read_json(text: str, stage: Stage) -> Any | Rejected:
    def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON field")
            result[key] = value
        return result

    def reject_constant(_value: str) -> object:
        raise ValueError("Nonfinite JSON number")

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
    r"^vale\s+(?:on\b|off\b|styles?\s*=|.+?=\s*(?:yes|no|on|off)\b)", re.I | re.S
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


def parse_findings(payload: object, expected_path: str) -> list[Finding] | Rejected:
    if not is_object(payload) or len(payload) > 1:
        return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.LINT)
    if payload == {}:
        return []
    if set(payload) != {expected_path}:
        return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.LINT)
    alerts = next(iter(payload.values()))
    if not is_array(alerts):
        return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.LINT)
    findings: list[Finding] = []
    for alert in alerts:
        if not is_object(alert):
            return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.LINT)
        rule, line, raw_span = alert.get("Check"), alert.get("Line"), alert.get("Span")
        if not isinstance(rule, str) or rule not in TIERS or type(line) is not int or line < 1:
            return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.LINT)
        span = integers(raw_span, 1) if is_array(raw_span) else None
        if span is None or len(span) != 2 or span[1] < span[0]:
            return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.LINT)
        tier = TIERS[rule]
        if alert.get("Severity") != LEVELS[tier]:
            return Rejected(Failure.POLICY_DRIFT, Stage.LINT)
        message = alert.get("Message")
        if not isinstance(message, str) or not message or len(message) > 2000:
            return Rejected(Failure.INVALID_VALE_OUTPUT, Stage.LINT)
        findings.append(
            {
                "type": "FINDING",
                "tier": tier.value,
                "rule": rule,
                "line": line,
                "span": span,
                "message": message,
            }
        )
    return sorted(findings, key=lambda item: (item["line"], item["span"], item["rule"]))


def assess(paths: Sequence[Path], glossary: Path | None, binary: str) -> Assessment | Rejected:
    policy_bundle = verify_policy()
    if isinstance(policy_bundle, Rejected):
        return policy_bundle
    policy_digest = policy_bundle.policy_sha256
    resolved_binary = shutil.which(binary)
    if resolved_binary is None:
        return Rejected(Failure.VALE_UNAVAILABLE, Stage.VERSION)
    environment = {key: value for key, value in os.environ.items() if not key.startswith("VALE_")}
    version = run_vale(resolved_binary, ["--version"], environment, Stage.VERSION)
    if isinstance(version, Rejected):
        return version
    if version.strip() != "vale version " + VERSION:
        return Rejected(Failure.VALE_VERSION_MISMATCH, Stage.VERSION)

    entries: dict[str, Entry] = {}
    structured_glossary: Glossary | None = None
    scope: tuple[Glossary, Path] | None = None
    scope_root: Path | None = None
    glossary_digest: str | None = None
    documents: list[DocumentAssessment] = []
    with tempfile.TemporaryDirectory(prefix="text-assessment-") as directory:
        root = Path(directory)
        if glossary is not None:
            try:
                glossary_bytes = glossary.read_bytes()
                _ = glossary_bytes.decode("utf-8", errors="strict")
                frozen_glossary = root / (
                    "glossary.json" if glossary.suffix.lower() == ".json" else "GLOSSARY.md"
                )
                _ = frozen_glossary.write_bytes(glossary_bytes)
                if glossary.suffix.lower() == ".json":
                    parsed = load_glossary(frozen_glossary)
                    if isinstance(parsed, GlossaryRejected):
                        return Rejected(Failure.INVALID_GLOSSARY, Stage.GLOSSARY)
                    structured_glossary = parsed
                    scope_root = (glossary.parent / parsed.scope.root).resolve()
                    scope = (parsed, scope_root)
                    errors: list[str] = []
                else:
                    entries, errors = check(frozen_glossary, [])
            except (OSError, UnicodeError):
                return Rejected(Failure.INVALID_GLOSSARY, Stage.GLOSSARY)
            if errors:
                return Rejected(Failure.INVALID_GLOSSARY, Stage.GLOSSARY)
            glossary_digest = hashlib.sha256(glossary_bytes).hexdigest()
        for resource in policy_bundle.files:
            target = root / resource.relative
            target.parent.mkdir(parents=True, exist_ok=True)
            _ = target.write_bytes(resource.contents)
        config = root / ".vale.ini"
        _ = config.write_bytes(policy_bundle.cli_config)
        if entries:
            _ = (root / "styles/Slopsentral/Terminology.yml").write_text(
                glossary_rules(entries), encoding="utf-8"
            )
        for path in paths:
            try:
                if not path.is_file() or path.suffix.lower() not in (".md", ".mdx", ".txt"):
                    return Rejected(Failure.INVALID_INPUT, Stage.INPUT)
                text = path.read_bytes().decode("utf-8", errors="strict")
            except (OSError, UnicodeError):
                return Rejected(Failure.INVALID_INPUT, Stage.INPUT)
            lint_text = lint_input(text, path.suffix.lower())
            if isinstance(lint_text, Rejected):
                return lint_text
            terminology = "NOT_PROVIDED" if glossary is None else "IN_SCOPE"
            if scope is not None:
                for name in ("Terminology.yml", "TerminologyReview.yml"):
                    (root / "styles/Slopsentral" / name).unlink(missing_ok=True)
                scoped_glossary, scoped_root = scope
                if in_scope(scoped_glossary, path.resolve(), scoped_root):
                    for name, content in vale_rules(scoped_glossary):
                        _ = (root / "styles/Slopsentral" / name).write_text(
                            content, encoding="utf-8"
                        )
                else:
                    terminology = "OUT_OF_SCOPE"
            # Freeze the input once; metrics and findings must assess the same bytes.
            resolved = path.resolve()
            location = next(
                (
                    parent
                    for parent in (scope_root, Path.cwd())
                    if parent is not None and resolved.is_relative_to(parent)
                ),
                resolved.anchor,
            )
            relative = resolved.relative_to(location).with_suffix(path.suffix.lower())
            snapshot = root / "documents" / relative
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            _ = snapshot.write_bytes(lint_text.encode("utf-8"))
            common = ["--config", str(config)]
            raw_metrics = run_vale(
                resolved_binary, [*common, "ls-metrics", str(snapshot)], environment, Stage.METRICS
            )
            if isinstance(raw_metrics, Rejected):
                return raw_metrics
            payload = read_json(raw_metrics, Stage.METRICS)
            if isinstance(payload, Rejected):
                return payload
            metrics = parse_metrics(payload)
            # Vale's metrics skip headings and table cells, which lint still reads.
            no_sentences = metrics == Rejected(Failure.NO_PROSE, Stage.METRICS)
            if isinstance(metrics, Rejected) and not no_sentences:
                return metrics
            raw_alerts = run_vale(
                resolved_binary,
                [*common, "--output=JSON", "--no-exit", str(snapshot)],
                environment,
                Stage.LINT,
            )
            if isinstance(raw_alerts, Rejected):
                return raw_alerts
            payload = read_json(raw_alerts, Stage.LINT)
            if isinstance(payload, Rejected):
                return payload
            findings = parse_findings(payload, str(snapshot))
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
            documents.append(document)
    return {
        "type": "ASSESSED" if glossary is not None else "INCOMPLETE",
        "schemaVersion": 2,
        "engine": {"type": "VALE", "version": VERSION, "policySha256": policy_digest},
        "glossary": (
            {
                "type": "CHECKED",
                "entries": (
                    len(structured_glossary.entries)
                    if structured_glossary is not None
                    else len(entries)
                ),
                "sourceSha256": glossary_digest,
            }
            if glossary is not None
            else {"type": "NOT_PROVIDED"}
        ),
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
