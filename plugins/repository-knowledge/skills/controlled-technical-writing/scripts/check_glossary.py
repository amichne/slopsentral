#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["jsonschema==4.26.0"]
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///

from __future__ import annotations

import argparse
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Never, TypedDict

from glossary_json import command

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

TERM = r"[A-Z][A-Z0-9]*(?:[ -][A-Z0-9]+)*"
MARKER = re.compile(rf"§({TERM})§")
ANY_MARKER = re.compile(r"§([^§\n]+)§")
ENTRY = re.compile(rf"^\s*[-*]\s+§(?P<term>{TERM})§(?:\s*:\s*(?P<definition>.*))?$")
SYNONYMS = re.compile(r"^\s+[-*]\s+Known synonyms:\s*(?P<synonyms>.*)$")


class Entry(TypedDict):
    line: int
    definition: str
    # None until the entry gives its known synonyms. An explicit `none` is an empty list.
    synonyms: list[str] | None


def visible_markdown(text: str) -> str:
    lines: list[str] = []
    fenced = False
    for line in text.splitlines():
        if re.match(r"^\s*```", line):
            fenced = not fenced
            continue
        if not fenced:
            lines.append(re.sub(r"`[^`\n]*`", " ", line))
    return "\n".join(lines)


def unreadable(error: OSError) -> Never:
    """A directory that cannot be read is a failure. `rglob` would leave its documents out."""
    raise error


def document_paths(paths: Sequence[Path]) -> list[Path]:
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            files += sorted(
                folder / name
                for folder, _, names in path.walk(on_error=unreadable)
                for name in names
                if name.endswith(".md")
            )
        else:
            files.append(path)
    return list(dict.fromkeys(files))


def normalized(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def occurrence(text: str, phrase: str) -> re.Match[str] | None:
    return re.search(
        rf"(?<![A-Za-z0-9]){re.escape(phrase)}(?![A-Za-z0-9])",
        text,
        re.IGNORECASE,
    )


def parse_entries(glossary: Path, text: str) -> tuple[dict[str, Entry], list[str]]:
    errors: list[str] = []
    entries: dict[str, Entry] = {}
    current_term: str | None = None
    for line_number, line in enumerate(text.splitlines(), 1):
        where = f"{glossary}:{line_number}"
        if match := ENTRY.match(line):
            term = match.group("term")
            definition = (match.group("definition") or "").strip()
            if term in entries:
                errors.append(
                    f"{where}: duplicate definition for §{term}§ "
                    f"(first at line {entries[term]['line']})"
                )
                current_term = None
                continue
            entries[term] = {"line": line_number, "definition": definition, "synonyms": None}
            current_term = term
            if not definition:
                errors.append(f"{where}: missing definition for §{term}§")
        elif match := SYNONYMS.match(line):
            if current_term is None:
                errors.append(f"{where}: orphan known synonyms field")
            elif entries[current_term]["synonyms"] is not None:
                errors.append(f"{where}: duplicate known synonyms for §{current_term}§")
            else:
                synonyms, faults = parse_synonyms(match.group("synonyms").strip(), current_term)
                entries[current_term]["synonyms"] = synonyms
                errors.extend(f"{where}: {fault}" for fault in faults)
        elif line.strip() and not line[:1].isspace():
            current_term = None
    return entries, errors


def parse_synonyms(value: str, term: str) -> tuple[list[str], list[str]]:
    if not value:
        return [], [f"missing known synonyms value for §{term}§"]
    if value.casefold() == "none":
        return [], []
    parts = [part.strip() for part in value.split(",")]
    synonyms = [part for part in parts if part]
    return synonyms, [] if synonyms == parts else [f"empty known synonym for §{term}§"]


def entry_errors(glossary: Path, text: str, entries: Mapping[str, Entry]) -> Iterator[str]:
    """Find an incomplete entry, and a term that the glossary itself writes in a wrong form."""
    if not entries:
        yield f"{glossary}: no glossary entries found"
    for term, entry in entries.items():
        if entry["synonyms"] is None:
            yield (
                f"{glossary}:{entry['line']}: missing known synonyms for §{term}§; "
                "write an explicit list or none"
            )
    for marker in ANY_MARKER.finditer(text):
        if not MARKER.fullmatch(marker.group(0)):
            yield f"{glossary}: invalid glossary marker {marker.group(0)!r}"
    for term in MARKER.findall(text):
        if term not in entries:
            yield f"{glossary}: undefined glossary term §{term}§"
    unmarked = MARKER.sub(" ", text)
    for term in entries:
        if re.search(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", unmarked):
            yield f"{glossary}: bare glossary-internal term {term}; write §{term}§"


def shadowing_errors(glossary: Path, entries: Mapping[str, Entry]) -> Iterator[str]:
    """Find two entries that claim one label or one definition."""
    label_owners: dict[str, str] = {}
    for term in entries:
        owner = label_owners.setdefault(normalized(term), term)
        if owner != term:
            yield f"{glossary}: semantic shadowing between §{owner}§ and §{term}§"
    definitions: dict[str, str] = {}
    for term, entry in entries.items():
        definition = normalized(entry["definition"])
        owner = definitions.setdefault(definition, term) if definition else term
        if owner != term:
            yield (
                f"{glossary}: semantic shadowing: §{owner}§ and §{term}§ have identical definitions"
            )
    for term, entry in entries.items():
        yield from synonym_errors(glossary, term, entry["synonyms"] or [], label_owners)


def synonym_errors(
    glossary: Path, term: str, synonyms: Sequence[str], label_owners: dict[str, str]
) -> Iterator[str]:
    """Compare each synonym with the labels so far, and add it to `label_owners`."""
    seen: set[str] = set()
    for synonym in synonyms:
        label = normalized(synonym)
        if not label:
            yield f"{glossary}: empty known synonym for §{term}§"
        elif label == normalized(term):
            yield f"{glossary}: known synonym {synonym!r} repeats §{term}§"
        elif label in seen:
            yield f"{glossary}: duplicate known synonym {synonym!r} for §{term}§"
        else:
            seen.add(label)
            owner = label_owners.setdefault(label, term)
            if owner != term:
                yield (
                    f"{glossary}: semantic shadowing: known synonym {synonym!r} "
                    f"for §{term}§ already names §{owner}§"
                )


def used_synonyms(text: str, entries: Mapping[str, Entry]) -> Iterator[tuple[str, str]]:
    """Give each term with a known synonym that the text uses."""
    for term, entry in entries.items():
        for synonym in entry["synonyms"] or []:
            if occurrence(text, synonym):
                yield term, synonym


def prose_errors(glossary: Path, text: str, entries: Mapping[str, Entry]) -> Iterator[str]:
    prose = "\n".join("" if SYNONYMS.match(line) else line for line in text.splitlines())
    for term, synonym in used_synonyms(MARKER.sub(" ", prose), entries):
        yield (
            f"{glossary}: known synonym {synonym!r} appears outside its "
            f"field; migrate to §{term}§ or clarify the intended meaning"
        )


def document_errors(path: Path, entries: Mapping[str, Entry]) -> Iterator[str]:
    text = visible_markdown(path.read_text(encoding="utf-8"))
    for marker in ANY_MARKER.finditer(text):
        if not MARKER.fullmatch(marker.group(0)):
            yield f"{path}: invalid glossary marker {marker.group(0)!r}"
        else:
            yield f"{path}: marker outside glossary {marker.group(0)}; write {marker.group(1)}"
    for term, synonym in used_synonyms(text, entries):
        yield (
            f"{path}: known synonym {synonym!r} maps to §{term}§; "
            f"migrate to {term} or clarify the intended meaning"
        )


def check(glossary: Path, documents: Sequence[Path]) -> tuple[dict[str, Entry], list[str]]:
    text = visible_markdown(glossary.read_text(encoding="utf-8"))
    entries, errors = parse_entries(glossary, text)
    errors.extend(entry_errors(glossary, text, entries))
    errors.extend(shadowing_errors(glossary, entries))
    errors.extend(prose_errors(glossary, text, entries))
    for path in document_paths(documents):
        errors.extend(document_errors(path, entries))
    return entries, errors


@dataclass(frozen=True, slots=True)
class SelfTest:
    glossary: str
    document: str
    # Part of one required error. An empty text requires a glossary without errors.
    error: str


SELF_TESTS = (
    SelfTest(
        "- §REQUEST§: A unit of work.\n  - Known synonyms: work request, job\n",
        "Send the REQUEST.\n`§REQUEST§` is code.\n",
        "",
    ),
    SelfTest(
        "- §REQUEST§: A unit of work.\n  - Known synonyms: work request, job\n",
        "Send the work request.\n",
        "migrate to REQUEST or clarify",
    ),
    SelfTest(
        "- §REQUEST§: A REQUEST unit.\n  - Known synonyms: work request\n",
        "",
        "bare glossary-internal term",
    ),
    SelfTest(
        "- §REQUEST§: A unit of work.\n  - Known synonyms: work request\n",
        "Send the §REQUEST§.\n",
        "marker outside glossary",
    ),
    SelfTest(
        "- §REQUEST§: A unit related to §MISSING§.\n  - Known synonyms: work request\n",
        "",
        "undefined glossary term",
    ),
    SelfTest(
        "- §REQUEST§: A unit of work.\n"
        "  - Known synonyms: work request\n"
        "- §REQUEST§: Another meaning.\n"
        "  - Known synonyms: job\n",
        "",
        "duplicate definition",
    ),
    SelfTest("- §REQUEST§: A unit of work.\n", "", "missing known synonyms"),
    SelfTest("- §REQUEST§\n  - Known synonyms: work request\n", "", "missing definition"),
    SelfTest(
        "- §REQUEST§: A unit of work.\n"
        "  - Known synonyms: job\n"
        "- §JOB§: A scheduled task.\n"
        "  - Known synonyms: none\n",
        "",
        "semantic shadowing",
    ),
)


def self_test() -> list[str]:
    """Return one line for each packaged example that has a wrong result."""
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as directory:
        glossary = Path(directory) / "GLOSSARY.md"
        document = Path(directory) / "guide.md"
        for case in SELF_TESTS:
            _ = glossary.write_text(case.glossary, encoding="utf-8")
            _ = document.write_text(case.document, encoding="utf-8")
            errors = check(glossary, [document])[1]
            found = any(case.error in error for error in errors) if case.error else not errors
            if not found:
                failures.append(f"Self-test expected {case.error or 'no error'!r}, found {errors}")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check canonical glossary definitions, synonyms, and prose."
    )
    _ = parser.add_argument("--self-test", action="store_true")
    _ = parser.add_argument("glossary", nargs="?", type=Path)
    _ = parser.add_argument("documents", nargs="*", type=Path)
    _ = parser.add_argument(
        "--render", type=Path, help="Generate a Markdown view of a JSON glossary"
    )
    _ = parser.add_argument("--check-render", type=Path, help="Reject a stale Markdown view")
    _ = parser.add_argument(
        "--vale-dir", type=Path, help="Generate glossary rules in a new local directory"
    )
    args = parser.parse_args()

    if args.self_test:
        failures = self_test()
        if failures:
            print("\n".join(failures), file=sys.stderr)
            return 1
        print("Self-test passed.")
        return 0
    if args.glossary is None:
        parser.error("the following arguments are required: glossary")

    if args.glossary.suffix.lower() == ".json":
        return command(args.glossary, args.documents, args.render, args.check_render, args.vale_dir)
    if args.render or args.check_render or args.vale_dir:
        parser.error("Structured output needs a JSON glossary")

    try:
        documents = document_paths(args.documents)
        entries, errors = check(args.glossary, documents)
    except (OSError, UnicodeError) as error:
        print(error, file=sys.stderr)
        return 1

    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1

    print(f"Glossary OK: {len(entries)} terms across {len(documents)} documents.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
