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
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from collections.abc import Sequence

TERM = r"[A-Z][A-Z0-9]*(?:[ -][A-Z0-9]+)*"
MARKER = re.compile(rf"§({TERM})§")
ANY_MARKER = re.compile(r"§([^§\n]+)§")
ENTRY = re.compile(
    rf"^\s*[-*]\s+§(?P<term>{TERM})§(?:\s*:\s*(?P<definition>.*))?$"
)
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


def document_paths(paths: Sequence[Path]) -> list[Path]:
    files: list[Path] = []
    for path in paths:
        files.extend(sorted(path.rglob("*.md")) if path.is_dir() else [path])
    return list(dict.fromkeys(files))


def normalized(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def occurrence(text: str, phrase: str) -> re.Match[str] | None:
    return re.search(
        rf"(?<![A-Za-z0-9]){re.escape(phrase)}(?![A-Za-z0-9])",
        text,
        re.IGNORECASE,
    )


def check(glossary: Path, documents: Sequence[Path]) -> tuple[dict[str, Entry], list[str]]:
    errors: list[str] = []
    glossary_text = visible_markdown(glossary.read_text(encoding="utf-8"))
    entries: dict[str, Entry] = {}
    current_term: str | None = None

    for line_number, line in enumerate(glossary_text.splitlines(), 1):
        match = ENTRY.match(line)
        if match:
            term = match.group("term")
            definition = (match.group("definition") or "").strip()
            if term in entries:
                errors.append(
                    f"{glossary}:{line_number}: duplicate definition for §{term}§ "
                    f"(first at line {entries[term]['line']})"
                )
                current_term = None
                continue
            entries[term] = {
                "line": line_number,
                "definition": definition,
                "synonyms": None,
            }
            current_term = term
            if not definition:
                errors.append(f"{glossary}:{line_number}: missing definition for §{term}§")
            continue

        synonym_match = SYNONYMS.match(line)
        if synonym_match:
            if current_term is None:
                errors.append(f"{glossary}:{line_number}: orphan known synonyms field")
                continue
            entry = entries[current_term]
            if entry["synonyms"] is not None:
                errors.append(
                    f"{glossary}:{line_number}: duplicate known synonyms for "
                    f"§{current_term}§"
                )
                continue
            value = synonym_match.group("synonyms").strip()
            if not value:
                errors.append(
                    f"{glossary}:{line_number}: missing known synonyms value for "
                    f"§{current_term}§"
                )
                entry["synonyms"] = []
            elif value.casefold() == "none":
                entry["synonyms"] = []
            else:
                parts = [part.strip() for part in value.split(",")]
                if any(not part for part in parts):
                    errors.append(
                        f"{glossary}:{line_number}: empty known synonym for "
                        f"§{current_term}§"
                    )
                entry["synonyms"] = [part for part in parts if part]
            continue

        if line.strip() and not line[:1].isspace():
            current_term = None

    if not entries:
        errors.append(f"{glossary}: no glossary entries found")
    for term, entry in entries.items():
        if entry["synonyms"] is None:
            errors.append(
                f"{glossary}:{entry['line']}: missing known synonyms for §{term}§; "
                "write an explicit list or none"
            )

    for marker in ANY_MARKER.finditer(glossary_text):
        if not MARKER.fullmatch(marker.group(0)):
            errors.append(f"{glossary}: invalid glossary marker {marker.group(0)!r}")
    for term in MARKER.findall(glossary_text):
        if term not in entries:
            errors.append(f"{glossary}: undefined glossary term §{term}§")

    unmarked = MARKER.sub(" ", glossary_text)
    for term in entries:
        if re.search(
            rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])",
            unmarked,
        ):
            errors.append(
                f"{glossary}: bare glossary-internal term {term}; write §{term}§"
            )

    label_owners: dict[str, str] = {}
    for term in entries:
        label = normalized(term)
        owner = label_owners.get(label)
        if owner and owner != term:
            errors.append(
                f"{glossary}: semantic shadowing between §{owner}§ and §{term}§"
            )
        else:
            label_owners[label] = term

    definitions: dict[str, str] = {}
    for term, entry in entries.items():
        definition = normalized(entry["definition"])
        if not definition:
            continue
        owner = definitions.get(definition)
        if owner and owner != term:
            errors.append(
                f"{glossary}: semantic shadowing: §{owner}§ and §{term}§ "
                "have identical definitions"
            )
        else:
            definitions[definition] = term

    for term, entry in entries.items():
        seen: set[str] = set()
        for synonym in entry["synonyms"] or []:
            label = normalized(synonym)
            if not label:
                errors.append(f"{glossary}: empty known synonym for §{term}§")
                continue
            if label == normalized(term):
                errors.append(
                    f"{glossary}: known synonym {synonym!r} repeats §{term}§"
                )
                continue
            if label in seen:
                errors.append(
                    f"{glossary}: duplicate known synonym {synonym!r} for §{term}§"
                )
                continue
            seen.add(label)
            owner = label_owners.get(label)
            if owner and owner != term:
                errors.append(
                    f"{glossary}: semantic shadowing: known synonym {synonym!r} "
                    f"for §{term}§ already names §{owner}§"
                )
            else:
                label_owners[label] = term

    glossary_prose = "\n".join(
        "" if SYNONYMS.match(line) else line
        for line in glossary_text.splitlines()
    )
    glossary_prose = MARKER.sub(" ", glossary_prose)
    for term, entry in entries.items():
        for synonym in entry["synonyms"] or []:
            if occurrence(glossary_prose, synonym):
                errors.append(
                    f"{glossary}: known synonym {synonym!r} appears outside its "
                    f"field; migrate to §{term}§ or clarify the intended meaning"
                )

    for path in document_paths(documents):
        text = visible_markdown(path.read_text(encoding="utf-8"))
        for marker in ANY_MARKER.finditer(text):
            if not MARKER.fullmatch(marker.group(0)):
                errors.append(f"{path}: invalid glossary marker {marker.group(0)!r}")
            else:
                errors.append(
                    f"{path}: marker outside glossary {marker.group(0)}; "
                    f"write {marker.group(1)}"
                )
        for term, entry in entries.items():
            for synonym in entry["synonyms"] or []:
                if occurrence(text, synonym):
                    errors.append(
                        f"{path}: known synonym {synonym!r} maps to §{term}§; "
                        f"migrate to {term} or clarify the intended meaning"
                    )

    return entries, errors


def self_test() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        glossary = root / "GLOSSARY.md"
        document = root / "guide.md"
        _ = glossary.write_text(
            "- §REQUEST§: A unit of work.\n"
            "  - Known synonyms: work request, job\n",
            encoding="utf-8",
        )
        _ = document.write_text("Send the REQUEST.\n`§REQUEST§` is code.\n", encoding="utf-8")
        assert not check(glossary, [document])[1]
        _ = document.write_text("Send the work request.\n", encoding="utf-8")
        assert any(
            "migrate to REQUEST or clarify" in error
            for error in check(glossary, [document])[1]
        )
        _ = glossary.write_text(
            "- §REQUEST§: A REQUEST unit.\n"
            "  - Known synonyms: work request\n",
            encoding="utf-8",
        )
        assert any(
            "bare glossary-internal term" in error
            for error in check(glossary, [])[1]
        )
        _ = glossary.write_text(
            "- §REQUEST§: A unit of work.\n"
            "  - Known synonyms: work request\n",
            encoding="utf-8",
        )
        _ = document.write_text("Send the §REQUEST§.\n", encoding="utf-8")
        errors = check(glossary, [document])[1]
        assert any("marker outside glossary" in error for error in errors)
        _ = glossary.write_text(
            "- §REQUEST§: A unit related to §MISSING§.\n"
            "  - Known synonyms: work request\n",
            encoding="utf-8",
        )
        assert any("undefined glossary term" in error for error in check(glossary, [])[1])
        _ = glossary.write_text(
            "- §REQUEST§: A unit of work.\n"
            "  - Known synonyms: work request\n"
            "- §REQUEST§: Another meaning.\n"
            "  - Known synonyms: job\n",
            encoding="utf-8",
        )
        assert any("duplicate definition" in error for error in check(glossary, [])[1])
        _ = glossary.write_text(
            "- §REQUEST§: A unit of work.\n",
            encoding="utf-8",
        )
        assert any("missing known synonyms" in error for error in check(glossary, [])[1])
        _ = glossary.write_text(
            "- §REQUEST§\n"
            "  - Known synonyms: work request\n",
            encoding="utf-8",
        )
        assert any("missing definition" in error for error in check(glossary, [])[1])
        _ = glossary.write_text(
            "- §REQUEST§: A unit of work.\n"
            "  - Known synonyms: job\n"
            "- §JOB§: A scheduled task.\n"
            "  - Known synonyms: none\n",
            encoding="utf-8",
        )
        assert any("semantic shadowing" in error for error in check(glossary, [])[1])


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check canonical glossary definitions, synonyms, and prose."
    )
    _ = parser.add_argument("--self-test", action="store_true")
    _ = parser.add_argument("glossary", nargs="?", type=Path)
    _ = parser.add_argument("documents", nargs="*", type=Path)
    _ = parser.add_argument("--render", type=Path, help="Generate a Markdown view of a JSON glossary")
    _ = parser.add_argument("--check-render", type=Path, help="Reject a stale Markdown view")
    _ = parser.add_argument("--vale-dir", type=Path, help="Generate glossary rules in a new local directory")
    args = parser.parse_args()

    if args.self_test:
        self_test()
        print("Self-test passed.")
        return 0
    if args.glossary is None:
        parser.error("the following arguments are required: glossary")

    if args.glossary.suffix.lower() == ".json":
        from glossary_json import command
        return command(args.glossary, args.documents, args.render, args.check_render, args.vale_dir)
    if args.render or args.check_render or args.vale_dir:
        parser.error("Structured output needs a JSON glossary")

    try:
        entries, errors = check(args.glossary, args.documents)
    except (OSError, UnicodeError) as error:
        print(error, file=sys.stderr)
        return 1

    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1

    print(
        f"Glossary OK: {len(entries)} terms across "
        f"{len(document_paths(args.documents))} documents."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
