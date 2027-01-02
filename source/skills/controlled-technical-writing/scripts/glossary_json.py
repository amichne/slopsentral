"""Parse one local JSON contract into immutable concepts and scoped forms."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal, Never, TypedDict, TypeGuard, assert_never

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError

if TYPE_CHECKING:
    from collections.abc import Iterator

    from jsonschema.protocols import Validator

SCHEMA = Path(__file__).resolve().parents[1] / "references/glossary.schema.json"
DOCUMENT_SUFFIXES = frozenset({".md", ".mdx", ".txt"})


class FailureCode(StrEnum):
    IO = "IO"
    INPUT = "INPUT"
    STALE_VIEW = "STALE_VIEW"
    SYNTAX = "SYNTAX"
    GRAMMAR = "GRAMMAR"
    COLLISION = "COLLISION"
    REFERENCE = "REFERENCE"
    SCOPE = "SCOPE"


@dataclass(frozen=True, slots=True)
class Rejected:
    code: FailureCode
    detail: str


class _Usage(TypedDict):
    url: str
    locator: str
    examined: str
    meaning: str


class _Source(TypedDict):
    path: str
    locator: str


class _UsageEvidence(TypedDict):
    type: Literal["USAGE"]
    usage: _Usage


class _Justification(TypedDict):
    type: Literal["JUSTIFICATION"]
    text: str


class _RawForm(TypedDict):
    type: Literal["REPLACE", "REVIEW"]
    form: str
    reason: str
    evidence: list[_UsageEvidence | _Justification]


class _RawEntry(TypedDict):
    id: str
    term: str
    definition: str
    scope: str
    example: str
    distinction: str
    usage: list[_Usage]
    localSources: list[_Source]
    justification: str
    related: list[str]
    rejectedForms: list[_RawForm]


class _RawScope(TypedDict):
    root: str
    include: list[str]
    exclude: list[str]


class _RawReview(TypedDict):
    type: Literal["PROVISIONAL"]
    reason: str


type JsonValue = str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]


class _RawGlossary(TypedDict):
    type: Literal["GLOSSARY"]
    schemaVersion: Literal[1]
    domain: str
    review: _RawReview
    scope: _RawScope
    entries: list[_RawEntry]


@dataclass(frozen=True, slots=True)
class Usage:
    url: str
    locator: str
    examined: str
    meaning: str


@dataclass(frozen=True, slots=True)
class LocalSource:
    path: str
    locator: str


@dataclass(frozen=True, slots=True)
class UsageEvidence:
    usage: Usage


@dataclass(frozen=True, slots=True)
class Justification:
    text: str


type Evidence = UsageEvidence | Justification


@dataclass(frozen=True, slots=True)
class _Replacement:
    form: str
    reason: str
    evidence: tuple[Evidence, ...]


@dataclass(frozen=True, slots=True)
class _Review:
    form: str
    reason: str
    evidence: tuple[Evidence, ...]


type Replacement = _Replacement
type Review = _Review
type RejectedForm = Replacement | Review


@dataclass(frozen=True, slots=True)
class _Entry:
    id: str
    term: str
    definition: str
    scope: str
    example: str
    distinction: str
    usage: tuple[Usage, ...]
    local_sources: tuple[LocalSource, ...]
    justification: str
    related: tuple[str, ...]
    rejected_forms: tuple[RejectedForm, ...]


type Entry = _Entry


@dataclass(frozen=True, slots=True)
class _Scope:
    root: str
    include: tuple[str, ...]
    exclude: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Glossary:
    domain: str
    review_reason: str
    scope: _Scope
    entries: tuple[Entry, ...]
    source_sha256: str


type Glossary = _Glossary


@dataclass(frozen=True, slots=True)
class Canonical:
    label: str


@dataclass(frozen=True, slots=True)
class Occurrence:
    entry: Entry
    form: RejectedForm | Canonical
    path: Path
    line: int
    start: int
    end: int


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            msg = "Duplicate JSON key"
            raise ValueError(msg)
        result[key] = value
    return result


def _nonfinite(_value: str) -> object:
    msg = "Nonfinite JSON number"
    raise ValueError(msg)


def _mapping(value: object) -> TypeGuard[dict[object, object]]:
    return isinstance(value, dict)


def _list(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def _is_json(value: object) -> TypeGuard[JsonValue]:
    if value is None or isinstance(value, (str, int, float, bool)):
        return True
    if _list(value):
        return all(_is_json(item) for item in value)
    if _mapping(value):
        return all(isinstance(key, str) and _is_json(item) for key, item in value.items())
    return False


def _conforms(value: JsonValue, validator: Validator) -> TypeGuard[_RawGlossary]:
    # The pinned local schema establishes the complete TypedDict shape once.
    return validator.is_valid(value)


def _usage(raw: _Usage) -> Usage:
    return Usage(raw["url"], raw["locator"], raw["examined"], raw["meaning"])


def _evidence(raw: _UsageEvidence | _Justification) -> Evidence:
    match raw["type"]:
        case "USAGE":
            return UsageEvidence(_usage(raw["usage"]))
        case "JUSTIFICATION":
            return Justification(raw["text"])
    assert_never(raw["type"])


def _form(raw: _RawForm) -> RejectedForm:
    evidence = tuple(_evidence(item) for item in raw["evidence"])
    match raw["type"]:
        case "REPLACE":
            return _Replacement(raw["form"], raw["reason"], evidence)
        case "REVIEW":
            return _Review(raw["form"], raw["reason"], evidence)
    assert_never(raw["type"])


def _normalized(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def _scope(raw: _RawScope) -> _Scope | Rejected:
    root = PurePosixPath(raw["root"])
    if root.is_absolute() or "\\" in raw["root"] or ":" in raw["root"]:
        return Rejected(FailureCode.SCOPE, "The scope root must be a relative POSIX path")
    for pattern in (*raw["include"], *raw["exclude"]):
        if pattern.startswith("/") or ".." in pattern.split("/") or "***" in pattern:
            return Rejected(FailureCode.SCOPE, "Invalid document glob")
    return _Scope(raw["root"], tuple(raw["include"]), tuple(raw["exclude"]))


def _entry(raw: _RawEntry) -> Entry:
    return _Entry(
        raw["id"],
        raw["term"],
        raw["definition"],
        raw["scope"],
        raw["example"],
        raw["distinction"],
        tuple(_usage(use) for use in raw["usage"]),
        tuple(LocalSource(source["path"], source["locator"]) for source in raw["localSources"]),
        raw["justification"],
        tuple(raw["related"]),
        tuple(_form(form) for form in raw["rejectedForms"]),
    )


def _is_repository_relative(source: LocalSource) -> bool:
    path = PurePosixPath(source.path)
    return not (
        path.is_absolute() or ".." in path.parts or "\\" in source.path or ":" in source.path
    )


def _entries(raw: list[_RawEntry]) -> tuple[Entry, ...] | Rejected:
    entries = tuple(_entry(item) for item in raw)
    ids = {entry.id for entry in entries}
    if len(ids) != len(entries):
        return Rejected(FailureCode.COLLISION, "Duplicate concept identifier")
    labels: set[str] = set()
    definitions: set[str] = set()
    for entry in entries:
        definition = _normalized(entry.definition)
        if definition in definitions:
            return Rejected(FailureCode.COLLISION, "Identical definitions need concept review")
        definitions.add(definition)
        for form in (entry.term, *(form.form for form in entry.rejected_forms)):
            label = _normalized(form)
            if label in labels:
                return Rejected(
                    FailureCode.COLLISION, "A canonical or rejected form has multiple owners"
                )
            labels.add(label)
        if not all(_is_repository_relative(source) for source in entry.local_sources):
            return Rejected(FailureCode.SCOPE, "Local source citations must be repository-relative")
        if entry.id in entry.related or not ids.issuperset(entry.related):
            return Rejected(FailureCode.REFERENCE, "Unknown or self-referential related concept")
    return entries


def parse(source: bytes, validator: Validator) -> Glossary | Rejected:
    """Pure ingress: establish grammar, unique labels, references, and literal scope."""
    try:
        raw: object = json.loads(source, object_pairs_hook=_unique, parse_constant=_nonfinite)
    except ValueError:
        return Rejected(FailureCode.SYNTAX, "Invalid UTF-8 JSON or duplicate keys")
    if not _is_json(raw) or not _conforms(raw, validator):
        return Rejected(FailureCode.GRAMMAR, "The document violates glossary.schema.json")
    scope = _scope(raw["scope"])
    if isinstance(scope, Rejected):
        return scope
    entries = _entries(raw["entries"])
    if isinstance(entries, Rejected):
        return entries
    return _Glossary(
        raw["domain"],
        raw["review"]["reason"],
        scope,
        entries,
        hashlib.sha256(source).hexdigest(),
    )


def load_glossary(path: Path) -> Glossary | Rejected:
    """Read local bytes only. Citation URLs never reach an effect adapter."""
    try:
        schema = json.loads(SCHEMA.read_bytes())
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        source = path.read_bytes()
    except (OSError, UnicodeError, ValueError, SchemaError):
        return Rejected(FailureCode.IO, "The local glossary or bundled schema cannot be read")
    return parse(source, validator)


def _glob(pattern: str, path: str) -> bool:
    parts = re.split(r"(\*\*/|\*\*|\*|\?)", pattern)
    substitutions = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    regex = "".join(substitutions.get(part, re.escape(part)) for part in parts)
    return re.fullmatch(regex, path) is not None


def in_scope(glossary: Glossary, path: Path, scope_root: Path) -> bool:
    try:
        relative = path.relative_to(scope_root).as_posix()
    except ValueError:
        return False
    return any(_glob(pattern, relative) for pattern in glossary.scope.include) and not any(
        _glob(pattern, relative) for pattern in glossary.scope.exclude
    )


def _frontmatter_length(lines: list[str]) -> int:
    if not lines or lines[0].strip() != "---":
        return 0
    for length, line in enumerate(lines[1:], 2):
        if line.strip() in {"---", "..."}:
            return length
    return len(lines)


def _fence_after(fence: str, marker: str) -> str:
    """Return the open fence, or an empty text when the marker closes it."""
    if not fence:
        return marker
    return "" if marker[0] == fence[0] and len(marker) >= len(fence) else fence


def _visible(line: str) -> str:
    """Replace comments, code, and link targets with spaces, so that offsets stay the same."""
    line = re.sub(r"<!--.*?(?:-->|$)", lambda m: " " * len(m[0]), line)
    line = re.sub(r"(`+).*?\1", lambda m: " " * len(m[0]), line)
    line = re.sub(r"\]\([^\n]*?\)", lambda m: "]" + " " * (len(m[0]) - 1), line)
    return re.sub(r"https?://\S+", lambda m: " " * len(m[0]), line)


def prose_lines(text: str) -> tuple[str, ...]:
    """Conservative lexical view. Vale remains the native markup parser."""
    source = text.splitlines()
    frontmatter = _frontmatter_length(source)
    lines = [""] * frontmatter
    fence = ""
    comment = False
    for line in source[frontmatter:]:
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            fence = _fence_after(fence, marker[1])
            lines.append("")
        elif fence or line.startswith(("    ", "\t")):
            lines.append("")
        elif comment:
            comment = "-->" not in line
            lines.append("")
        else:
            comment = "<!--" in line and "-->" not in line
            lines.append(_visible(line))
    return tuple(lines)


def occurrences(glossary: Glossary, text: str, path: Path) -> tuple[Occurrence, ...]:
    found: list[Occurrence] = []
    lines = tuple(text.splitlines()) if path.suffix.lower() == ".txt" else prose_lines(text)
    for line_number, line in enumerate(lines, 1):
        for entry in glossary.entries:
            for form in (Canonical(entry.term), *entry.rejected_forms):
                label = form.label if isinstance(form, Canonical) else form.form
                pattern = rf"(?<!\w){re.escape(label)}(?!\w)"
                found.extend(
                    Occurrence(entry, form, path, line_number, match.start() + 1, match.end())
                    for match in re.finditer(pattern, line, re.IGNORECASE)
                )
    # Prefer the longest complete label at each overlapping lexical location.
    ordered = sorted(found, key=lambda item: (item.line, item.start, -item.end, item.entry.id))
    selected: list[Occurrence] = []
    for item in ordered:
        if selected and selected[-1].line == item.line and item.start <= selected[-1].end:
            continue
        selected.append(item)
    return tuple(selected)


def render_markdown(glossary: Glossary) -> str:
    """Serialize a reader view without becoming a second editable glossary."""
    lines = [
        "# Slopsentral Glossary",
        "",
        "Generated from `glossary.json`. Edit the JSON source.",
        "",
        glossary.domain + ".",
        glossary.review_reason,
        "",
        "## Terms",
        "",
    ]
    for entry in glossary.entries:
        lines.extend(
            [
                f"### {entry.term}",
                "",
                entry.definition,
                "",
                f"Scope: {entry.scope}",
                f"Example: {entry.example}",
                f"Distinction: {entry.distinction}",
                f"Justification: {entry.justification}",
                "",
                "Domain usage:",
                "",
            ]
        )
        lines.extend(
            f"- [{use.locator}]({use.url}), examined {use.examined}. {use.meaning}"
            for use in entry.usage
        )
        lines.extend(["", "Local evidence:", ""])
        lines.extend(f"- `{source.path}`: {source.locator}." for source in entry.local_sources)
        lines.extend(["", "Rejected forms:", ""])
        if not entry.rejected_forms:
            lines.append("No replacement or review target passed the evidence review.")
        for form in entry.rejected_forms:
            action = "Replacement" if isinstance(form, _Replacement) else "Context review"
            lines.append(f"- `{form.form}`: {action}. {form.reason}")
        lines.append("")
    return "\n".join(lines)


def vale_rules(glossary: Glossary) -> tuple[tuple[str, str], ...]:
    """Generate literal findings. Review targets never receive a replace action."""
    swaps: dict[str, str] = {}
    reviews: list[str] = []
    for entry in glossary.entries:
        for form in entry.rejected_forms:
            match form:
                case _Replacement():
                    swaps[re.escape(form.form)] = entry.term
                case _Review():
                    reviews.append(re.escape(form.form))
    rules: list[tuple[str, str]] = []
    if swaps:
        rules.append(
            (
                "Terminology.yml",
                "extends: substitution\nlevel: error\nignorecase: true\naction:\n  name: replace\nmessage: \"Use '%s' instead of the recorded incorrect form '%s'. Examine its scope.\"\nswap: "
                + json.dumps(swaps, ensure_ascii=True)
                + "\n",
            )
        )
    if reviews:
        rules.append(
            (
                "TerminologyReview.yml",
                "extends: existence\nlevel: suggestion\nignorecase: true\nmessage: \"Compare '%s' with its glossary definition. Replace it with the canonical term only when it names that concept.\"\ntokens: "
                + json.dumps(reviews, ensure_ascii=True)
                + "\n",
            )
        )
    return tuple(rules)


def occurrence_output(item: Occurrence) -> dict[str, object]:
    match item.form:
        case Canonical(label=form):
            action = "CANONICAL"
        case _Replacement(form=form):
            action = "REPLACE"
        case _Review(form=form):
            action = "REVIEW"
    return {
        "type": action,
        "conceptId": item.entry.id,
        "canonical": item.entry.term,
        "form": form,
        "line": item.line,
        "span": [item.start, item.end],
    }


def _reject(rejection: Rejected) -> int:
    print(
        json.dumps({"type": "REJECTED", "code": rejection.code.value, "detail": rejection.detail})
    )
    return 2


def _unreadable(error: OSError) -> Never:
    """A directory that cannot be read is a failure. `rglob` would leave its documents out."""
    raise error


def _document_files(documents: list[Path]) -> Iterator[Path]:
    for document in documents:
        if document.is_dir():
            yield from sorted(
                folder / name
                for folder, _, names in document.walk(on_error=_unreadable)
                for name in names
                if Path(name).suffix.lower() in DOCUMENT_SUFFIXES
            )
        else:
            yield document


@dataclass(frozen=True, slots=True)
class _DocumentReport:
    path: Path
    in_scope: bool
    hits: tuple[Occurrence, ...]

    def output(self) -> dict[str, object]:
        return {
            "path": str(self.path),
            "type": "IN_SCOPE" if self.in_scope else "OUT_OF_SCOPE",
            "occurrences": [occurrence_output(item) for item in self.hits],
        }


def _examine(
    glossary: Glossary, scope_root: Path, documents: list[Path]
) -> list[_DocumentReport] | Rejected:
    reports: list[_DocumentReport] = []
    for file in dict.fromkeys(_document_files(documents)):
        if not file.is_file() or file.suffix.lower() not in DOCUMENT_SUFFIXES:
            return Rejected(
                FailureCode.INPUT, "Supply existing Markdown, MDX, or plain-text documents"
            )
        scoped = in_scope(glossary, file.resolve(), scope_root)
        hits = occurrences(glossary, file.read_text(encoding="utf-8"), file) if scoped else ()
        reports.append(_DocumentReport(file, scoped, hits))
    return reports


def _write_rules(glossary: Glossary, directory: Path) -> None:
    """Make the new directory visible only when it has every rule."""
    directory.parent.mkdir(parents=True, exist_ok=True)
    if directory.exists():
        raise FileExistsError(directory)
    with tempfile.TemporaryDirectory(dir=directory.parent, prefix=".glossary-") as stage:
        rules = Path(stage, directory.name)
        rules.mkdir()
        for name, content in vale_rules(glossary):
            _ = (rules / name).write_text(content, encoding="utf-8")
        _ = rules.rename(directory)


def _write_view(view: Path, markdown: str) -> None:
    """Replace the view in one step, with the mode that it had."""
    # A pipe or a terminal has nothing to replace, and a pipe has no path that `resolve` can give.
    if view.exists() and not view.is_file():
        _ = view.write_text(markdown, encoding="utf-8")
        return
    target = view.resolve()
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".glossary-") as stage:
        staged = Path(stage, target.name)
        _ = staged.write_text(markdown, encoding="utf-8")
        if target.exists():
            staged.chmod(target.stat().st_mode)
        _ = staged.replace(target)


def _write_outputs(
    glossary: Glossary, markdown: str, render: Path | None, vale_dir: Path | None
) -> None:
    """The view is first, because a second run can replace it. The rules need a new directory."""
    if vale_dir is not None and vale_dir.exists():
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(vale_dir))
    if render is not None:
        _write_view(render, markdown)
    if vale_dir is not None:
        _write_rules(glossary, vale_dir)


def command(
    path: Path,
    documents: list[Path],
    render: Path | None,
    check_render: Path | None,
    vale_dir: Path | None,
) -> int:
    """Outer file and JSON adapters. No document mutation or remote effect."""
    glossary = load_glossary(path)
    if isinstance(glossary, Rejected):
        return _reject(glossary)
    try:
        if render is not None and render.resolve() == path.resolve():
            return _reject(
                Rejected(FailureCode.INPUT, "The reader view cannot replace the JSON source")
            )
        reports = _examine(glossary, (path.parent / glossary.scope.root).resolve(), documents)
        if isinstance(reports, Rejected):
            return _reject(reports)
        markdown = render_markdown(glossary)
        if check_render is not None and check_render.read_text(encoding="utf-8") != markdown:
            return _reject(
                Rejected(
                    FailureCode.STALE_VIEW, "Regenerate the Markdown view from the JSON source"
                )
            )
        _write_outputs(glossary, markdown, render, vale_dir)
    except (OSError, UnicodeError) as error:
        message = f"A local document or output cannot be read or written: {error}"
        return _reject(Rejected(FailureCode.IO, message))
    print(
        json.dumps(
            {
                "type": "GLOSSARY_REPORT",
                "schemaVersion": 1,
                "sourceSha256": glossary.source_sha256,
                "entries": len(glossary.entries),
                "replacementTargets": sum(
                    isinstance(form, _Replacement)
                    for entry in glossary.entries
                    for form in entry.rejected_forms
                ),
                "reviewTargets": sum(
                    isinstance(form, _Review)
                    for entry in glossary.entries
                    for form in entry.rejected_forms
                ),
                "documents": [report.output() for report in reports],
            },
            sort_keys=True,
            indent=2,
        )
    )
    canonical = all(isinstance(hit.form, Canonical) for report in reports for hit in report.hits)
    return 0 if canonical else 1
