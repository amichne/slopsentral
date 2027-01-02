#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["ast-grep-py==0.51.3", "markdown-it-py==4.0.0", "pyyaml==6.0.3"]
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Judge repository claims against their evidence without network access or credentials.

An `AGENTS.claims` ledger or an OKF concept with `x-slopsentral-claims` declares
claims. Each has one sentence in one host section, plus
edges that pin evidence, require anchors, or depend on other claims. A page cites a
claim by id with a link to its ledger, such as `[text](AGENTS.claims#ID)`; that
reference binds a paraphrase in the host section, and anywhere else it is a mention.
`knowledge.lock` holds the attested version of each pinned anchor and the reviewed
digest of each referencing passage; only `confirm` writes it. Every authored Markdown
link is an implicit requirement, and every host must be reachable by links from the
root AGENTS.md. Only `links --external` uses the network.

`outline` and `read` navigate any Markdown page by the same `PATH#SLUG` addresses.
They need Git and read no ledger.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import http.client
import json
import os
import posixpath
import re
import subprocess
import sys
import tempfile
import time as clock
import tomllib
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, time
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, NewType, Protocol, TypeGuard, override
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

import yaml
from ast_grep_py import SgRoot
from markdown_it import MarkdownIt

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from ast_grep_py import SgNode
    from markdown_it.token import Token

LEDGER_NAME = "AGENTS.claims"
OKF_KEY = "x-slopsentral-claims"
OKF_QUERY = "x-slopsentral-claim="
FRONTMATTER = re.compile(r"\A---\r?\n(.*?)^---(?:\r?\n|\Z)", re.MULTILINE | re.DOTALL)
LOCK_NAME = "knowledge.lock"
ROOT_HOST = "AGENTS.md"
PLUGIN_MANIFEST = re.compile(r"source/plugins/[^/]+/plugin\.json")
LOCK_SCHEMA = 2
LEGACY_LOCK_SCHEMA = 1
CONTEXT_LINES = 3
GENERATED = "linguist-generated"
LINKS = "knowledge-links"

ClaimId = NewType("ClaimId", str)
RepoPath = NewType("RepoPath", str)

IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9._:-]*")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
LINES_SPEC = re.compile(r"(?P<path>[^#]+)#L(?P<start>[1-9][0-9]*)-L(?P<end>[1-9][0-9]*)")
SHA256 = re.compile(r"[0-9a-f]{64}")
INDEX = re.compile(r"0|[1-9][0-9]*")
HTML_ANCHOR = re.compile(r"<a\s[^>]*\b(?:id|name)=\"([^\"]+)\"")


# Ledger values


@dataclass(frozen=True, slots=True)
class Location:
    path: RepoPath
    line: int


@dataclass(frozen=True, slots=True)
class FileAnchor:
    path: RepoPath


@dataclass(frozen=True, slots=True)
class LinesAnchor:
    path: RepoPath
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class KeyAnchor:
    path: RepoPath
    pointer: tuple[str, ...]
    fragment: str


@dataclass(frozen=True, slots=True)
class KeysAnchor:
    path: RepoPath
    pointer: tuple[str, ...]
    fragment: str


@dataclass(frozen=True, slots=True)
class HeadingAnchor:
    path: RepoPath
    slug: str


@dataclass(frozen=True, slots=True)
class SymbolAnchor:
    path: RepoPath
    name: str


@dataclass(frozen=True, slots=True)
class SkillAnchor:
    plugin: str
    name: str


type Anchor = (
    FileAnchor | LinesAnchor | KeyAnchor | KeysAnchor | HeadingAnchor | SymbolAnchor | SkillAnchor
)


@dataclass(frozen=True, slots=True)
class ClaimRef:
    claim: ClaimId


type Target = Anchor | ClaimRef


class Relation(StrEnum):
    PINS = "pins"
    REQUIRES = "requires"
    DEPENDS_ON = "depends-on"


@dataclass(frozen=True, slots=True)
class Pins:
    target: Target
    line: int


@dataclass(frozen=True, slots=True)
class Requires:
    target: Target
    line: int


@dataclass(frozen=True, slots=True)
class DependsOn:
    claim: ClaimId
    line: int


type Edge = Pins | Requires | DependsOn


@dataclass(frozen=True, slots=True)
class Host:
    path: RepoPath
    slug: str


@dataclass(frozen=True, slots=True)
class Claim:
    identifier: ClaimId
    statement: str
    host: Host
    edges: tuple[Edge, ...]
    location: Location
    end_line: int


def describe(target: Target) -> str:  # noqa: PLR0911 -- one return per closed target kind
    match target:
        case FileAnchor(path):
            return f"file {path}"
        case LinesAnchor(path, start, end):
            return f"lines {path}#L{start}-L{end}"
        case KeyAnchor(path, _, fragment):
            return f"key {path}#{fragment}"
        case KeysAnchor(path, _, fragment):
            return f"keys {path}#{fragment}"
        case HeadingAnchor(path, slug):
            return f"heading {path}#{slug}"
        case SymbolAnchor(path, name):
            return f"symbol {path}::{name}"
        case SkillAnchor(plugin, name):
            return f"skill {plugin}:{name}"
        case ClaimRef(claim):
            return f"claim {claim}"


def host_text(host: Host) -> str:
    return f"{host.path}#{host.slug}"


def normalized(text: str) -> str:
    return " ".join(text.split())


def source_lines(text: str) -> list[str]:
    """Split at `\\n` only, keeping terminators, as Markdown and repo-lines-v1 count lines."""
    lines = [line + "\n" for line in text.split("\n")]
    lines[-1] = lines[-1].removesuffix("\n")
    return lines if lines[-1] else lines[:-1]


# Input errors


@dataclass(frozen=True, slots=True)
class CommandLine:
    """A claim id named as a command argument rather than in a ledger."""


@dataclass(frozen=True, slots=True)
class SyntaxFault:
    location: Location
    detail: str


@dataclass(frozen=True, slots=True)
class DuplicateId:
    claim: ClaimId
    locations: tuple[Location, ...]


@dataclass(frozen=True, slots=True)
class UnknownClaim:
    claim: ClaimId
    referrer: Location | CommandLine


@dataclass(frozen=True, slots=True)
class DependencyCycle:
    claims: tuple[ClaimId, ...]


@dataclass(frozen=True, slots=True)
class UnknownAnchorKind:
    location: Location
    kind: str


@dataclass(frozen=True, slots=True)
class UnknownSidecar:
    """A claim reference whose link target is not an authored ledger."""

    location: Location
    target: str


@dataclass(frozen=True, slots=True)
class NoMention:
    """`confirm --mention PATH ID` named a page that neither mentions nor once mentioned ID."""

    claim: ClaimId
    path: str


type InputError = (
    SyntaxFault
    | DuplicateId
    | UnknownClaim
    | DependencyCycle
    | UnknownAnchorKind
    | UnknownSidecar
    | NoMention
)


@dataclass(frozen=True, slots=True)
class InputErrors:
    errors: tuple[InputError, ...]


@dataclass(frozen=True, slots=True)
class Invalid:
    detail: str


# Grammar


@dataclass(frozen=True, slots=True)
class Word:
    text: str


@dataclass(frozen=True, slots=True)
class Quoted:
    text: str


type Token_ = Word | Quoted

ESCAPES = {'"': '"', "\\": "\\"}


def quoted(line: str, start: int) -> tuple[Quoted, int] | Invalid:
    characters: list[str] = []
    index = start + 1
    while index < len(line):
        character = line[index]
        if character == '"':
            return Quoted("".join(characters)), index + 1
        if character == "\\":
            escaped = ESCAPES.get(line[index + 1 : index + 2])
            if escaped is None:
                return Invalid('only \\" and \\\\ escapes are allowed')
            characters.append(escaped)
            index += 2
            continue
        characters.append(character)
        index += 1
    return Invalid("unterminated quoted statement")


def tokenize(line: str) -> tuple[Token_, ...] | Invalid:
    tokens: list[Token_] = []
    index = 0
    while index < len(line):
        if line[index].isspace():
            index += 1
            continue
        if line[index] == "#":
            break
        if line[index] == '"':
            parsed = quoted(line, index)
            if isinstance(parsed, Invalid):
                return parsed
            token, index = parsed
            if index < len(line) and not line[index].isspace():
                return Invalid("a quoted statement must end its token")
            tokens.append(token)
            continue
        end = index
        while end < len(line) and not line[end].isspace():
            end += 1
        word = line[index:end]
        if '"' in word:
            return Invalid(f"unexpected quote in {word!r}")
        tokens.append(Word(word))
        index = end
    return tuple(tokens)


def repo_path(text: str) -> RepoPath | Invalid:
    if (
        not text
        or "\\" in text
        or text.startswith("/")
        or any(part in {"", ".", ".."} for part in text.split("/"))
        or PurePosixPath(text).as_posix() != text
    ):
        return Invalid(f"not a normalized repository path: {text!r}")
    return RepoPath(text)


def fragment_path(spec: str, separator: str) -> tuple[RepoPath, str] | Invalid:
    path, found, rest = spec.partition(separator)
    if not found:
        return Invalid(f"expected PATH{separator}... in {spec!r}")
    parsed = repo_path(path)
    if isinstance(parsed, Invalid):
        return parsed
    return parsed, rest


def slugged(spec: str) -> tuple[RepoPath, str] | Invalid:
    parsed = fragment_path(spec, "#")
    if isinstance(parsed, Invalid):
        return parsed
    if not parsed[1]:
        return Invalid(f"expected a heading slug in {spec!r}")
    return parsed


def pointer(spec: str) -> tuple[RepoPath, tuple[str, ...], str] | Invalid:
    parsed = fragment_path(spec, "#")
    if isinstance(parsed, Invalid):
        return parsed
    path, fragment = parsed
    decoded = unquote(fragment)
    if decoded and not decoded.startswith("/"):
        return Invalid(f"a JSON pointer starts with '/': {fragment!r}")
    if re.search(r"~(?![01])", decoded):
        return Invalid(f"invalid JSON pointer escape: {fragment!r}")
    tokens = tuple(token.replace("~1", "/").replace("~0", "~") for token in decoded.split("/")[1:])
    return path, tokens, fragment


def lines_anchor(spec: str) -> LinesAnchor | Invalid:
    match = LINES_SPEC.fullmatch(spec)
    if match is None:
        return Invalid(f"expected PATH#Ln-Lm in {spec!r}")
    path = repo_path(match["path"])
    start, end = int(match["start"]), int(match["end"])
    if isinstance(path, Invalid):
        return path
    if end < start:
        return Invalid(f"a line range must not end before it starts: {spec!r}")
    return LinesAnchor(path, start, end)


def skill_anchor(spec: str) -> SkillAnchor | Invalid:
    plugin, found, name = spec.partition(":")
    if not found or not NAME.fullmatch(plugin) or not NAME.fullmatch(name):
        return Invalid(f"expected PLUGIN:NAME in {spec!r}")
    return SkillAnchor(plugin, name)


def symbol_anchor(spec: str) -> SymbolAnchor | Invalid:
    parsed = fragment_path(spec, "::")
    if isinstance(parsed, Invalid):
        return parsed
    if not parsed[1]:
        return Invalid(f"expected PATH::NAME in {spec!r}")
    return SymbolAnchor(*parsed)


class AnchorKind(StrEnum):
    FILE = "file"
    LINES = "lines"
    KEY = "key"
    KEYS = "keys"
    HEADING = "heading"
    SYMBOL = "symbol"
    SKILL = "skill"


def anchor(kind: AnchorKind, spec: str) -> Anchor | Invalid:  # noqa: PLR0911 -- one return per closed anchor kind
    match kind:
        case AnchorKind.FILE:
            path = repo_path(spec)
            return path if isinstance(path, Invalid) else FileAnchor(path)
        case AnchorKind.LINES:
            return lines_anchor(spec)
        case AnchorKind.KEY | AnchorKind.KEYS:
            parsed = pointer(spec)
            if isinstance(parsed, Invalid):
                return parsed
            return KeyAnchor(*parsed) if kind is AnchorKind.KEY else KeysAnchor(*parsed)
        case AnchorKind.HEADING:
            heading = slugged(spec)
            return heading if isinstance(heading, Invalid) else HeadingAnchor(*heading)
        case AnchorKind.SYMBOL:
            return symbol_anchor(spec)
        case AnchorKind.SKILL:
            return skill_anchor(spec)


def claim_id(text: str) -> ClaimId | Invalid:
    if IDENTIFIER.fullmatch(text) is None:
        return Invalid(f"not a claim id: {text!r}")
    return ClaimId(text)


def target(
    tokens: tuple[Token_, ...], location: Location
) -> Target | SyntaxFault | UnknownAnchorKind:
    match tokens:
        case (Word("claim"), Word(text)):
            identifier = claim_id(text)
            if isinstance(identifier, Invalid):
                return SyntaxFault(location, identifier.detail)
            return ClaimRef(identifier)
        case (Word(kind), Word(spec)):
            if kind not in AnchorKind:
                return UnknownAnchorKind(location, kind)
            parsed = anchor(AnchorKind(kind), spec)
            if isinstance(parsed, Invalid):
                return SyntaxFault(location, parsed.detail)
            return parsed
        case _:
            # Raw input: any other token shape is a named syntax failure.
            return SyntaxFault(location, "expected an anchor KIND SPEC or `claim ID`")


def edge(
    relation: Relation, rest: tuple[Token_, ...], location: Location
) -> Edge | SyntaxFault | UnknownAnchorKind:
    parsed = target(rest, location)
    if isinstance(parsed, SyntaxFault | UnknownAnchorKind):
        return parsed
    match relation:
        case Relation.PINS:
            return Pins(parsed, location.line)
        case Relation.REQUIRES:
            return Requires(parsed, location.line)
        case Relation.DEPENDS_ON:
            if isinstance(parsed, ClaimRef):
                return DependsOn(parsed.claim, location.line)
            return SyntaxFault(location, "depends-on takes `claim ID`")


@dataclass(slots=True)
class Draft:
    identifier: ClaimId
    statement: str
    location: Location
    host: Host | None = None
    edges: list[Edge] = field(default_factory=list[Edge])
    end_line: int = 0
    faulted: bool = False


def host_line(draft: Draft, rest: tuple[Token_, ...], location: Location) -> SyntaxFault | None:
    if draft.host is not None or draft.edges:
        return SyntaxFault(location, "a claim has one `in PATH#SLUG` line, before its edges")
    match rest:
        case (Word(spec),):
            parsed = slugged(spec)
            if isinstance(parsed, Invalid):
                return SyntaxFault(location, parsed.detail)
            draft.host = Host(*parsed)
            return None
        case _:
            # Raw input: any other host shape is a named syntax failure.
            return SyntaxFault(location, "expected `in PATH#SLUG`")


def edge_line(
    draft: Draft, relation: Relation, rest: tuple[Token_, ...], location: Location
) -> InputError | None:
    parsed = edge(relation, rest, location)
    if isinstance(parsed, SyntaxFault | UnknownAnchorKind):
        return parsed
    draft.edges.append(parsed)
    return None


def member(draft: Draft, tokens: tuple[Token_, ...], location: Location) -> InputError | None:
    match tokens:
        case (Word("in"), *rest):
            return host_line(draft, tuple(rest), location)
        case _ if draft.host is None:
            return SyntaxFault(location, "the first line of a claim must be `in PATH#SLUG`")
        case (Word(relation), *rest) if relation in Relation:
            return edge_line(draft, Relation(relation), tuple(rest), location)
        case _:
            # Raw input: any other line shape is a named syntax failure.
            return SyntaxFault(location, "expected `pins`, `requires`, or `depends-on`")


def heading_line(tokens: tuple[Token_, ...], location: Location) -> Draft | SyntaxFault:
    match tokens:
        case (Word("claim"), Word(text), Quoted(statement)) if normalized(statement):
            identifier = claim_id(text)
            if isinstance(identifier, Invalid):
                return SyntaxFault(location, identifier.detail)
            return Draft(identifier, statement, location, end_line=location.line)
        case _:
            return SyntaxFault(location, 'expected `claim ID "statement"`')


def finish(draft: Draft) -> Claim | SyntaxFault | None:
    if draft.faulted:
        return None
    if draft.host is None:
        return SyntaxFault(draft.location, f"claim {draft.identifier} has no `in` line")
    return Claim(
        draft.identifier,
        draft.statement,
        draft.host,
        tuple(draft.edges),
        draft.location,
        draft.end_line,
    )


def _no_claims() -> list[Claim]:
    return []


def _no_faults() -> list[InputError]:
    return []


@dataclass(slots=True)
class LedgerParser:
    """Line-oriented ledger parsing: claims open at column 0, members are indented."""

    path: RepoPath
    found: list[Claim] = field(default_factory=_no_claims)
    faults: list[InputError] = field(default_factory=_no_faults)
    draft: Draft | None = None

    def close(self) -> None:
        finished = None if self.draft is None else finish(self.draft)
        if isinstance(finished, Claim):
            self.found.append(finished)
        elif finished is not None:
            self.faults.append(finished)
        self.draft = None

    def fault(self, problem: InputError) -> None:
        self.faults.append(problem)
        if self.draft is not None:
            self.draft.faulted = True

    def open(self, tokens: tuple[Token_, ...], location: Location) -> None:
        self.close()
        opened = heading_line(tokens, location)
        if isinstance(opened, SyntaxFault):
            self.faults.append(opened)
        else:
            self.draft = opened

    def line(self, number: int, text: str) -> None:
        location = Location(self.path, number)
        tokens = tokenize(text)
        if isinstance(tokens, Invalid):
            self.fault(SyntaxFault(location, tokens.detail))
        elif not tokens:
            return
        elif not text[0].isspace():
            self.open(tokens, location)
        elif self.draft is None:
            self.faults.append(SyntaxFault(location, "an indented line needs a preceding claim"))
        else:
            self.draft.end_line = number
            problem = member(self.draft, tokens, location)
            if problem is not None:
                self.fault(problem)


def parse_ledger(
    path: RepoPath, text: str, *, start: int = 1
) -> tuple[list[Claim], list[InputError]]:
    parser = LedgerParser(path)
    for number, line in enumerate(source_lines(text), start=start):
        parser.line(number, line)
    parser.close()
    return parser.found, parser.faults


def concept_ledger(path: RepoPath, metadata: str) -> tuple[list[Claim], list[InputError]]:
    """Compose only the YAML nodes. Never construct or rewrite producer-specific metadata."""
    if re.search(r"\r(?!\n)|[\x85\u2028\u2029]", metadata):
        return [], [SyntaxFault(Location(path, 2), "use LF or CRLF in OKF frontmatter")]
    try:
        document = yaml.compose(metadata, Loader=yaml.SafeLoader)
    except (yaml.YAMLError, RecursionError) as exc:
        return [], [SyntaxFault(Location(path, 2), f"invalid OKF frontmatter: {exc}")]
    if not isinstance(document, yaml.MappingNode):
        return [], [SyntaxFault(Location(path, 2), "expected an OKF frontmatter mapping")]
    return concept_fields(path, document)


def concept_fields(
    path: RepoPath, document: yaml.MappingNode
) -> tuple[list[Claim], list[InputError]]:
    fields = [(key, value) for key, value in document.value if isinstance(key, yaml.ScalarNode)]
    entries = [(key, value) for key, value in fields if key.value == OKF_KEY]
    if not entries:
        return [], []
    key, block = entries[0]
    location = Location(path, key.start_mark.line + 2)
    types = [value for name, value in fields if name.value == "type"]
    if PurePosixPath(path).name in {"index.md", "log.md"}:
        return [], [SyntaxFault(location, f"{OKF_KEY} belongs on an OKF concept")]
    if not (
        len(types) == 1
        and isinstance(types[0], yaml.ScalarNode)
        and types[0].tag == "tag:yaml.org,2002:str"
        and types[0].value.strip()
    ):
        return [], [SyntaxFault(location, "expected one non-empty OKF type string")]
    # Only a literal scalar has a one-to-one mapping from ledger to physical lines.
    # Restrict its header so an alias cannot redirect retract into another field.
    if not (
        len(entries) == 1
        and isinstance(block, yaml.ScalarNode)
        and block.style == "|"
        and block.tag == "tag:yaml.org,2002:str"
        and block.start_mark.line == key.start_mark.line
        and block.start_mark.column > key.end_mark.column
    ):
        return [], [SyntaxFault(location, f"expected one literal block `{OKF_KEY}: |`")]
    found, faults = parse_ledger(path, block.value, start=location.line + 1)
    faults.extend(
        SyntaxFault(claim.location, f"an embedded claim must use `in {path}#SLUG`")
        for claim in found
        if claim.host.path != path
    )
    return found, faults


def embedded_ledger(path: RepoPath, data: bytes) -> tuple[list[Claim], list[InputError]]:
    if not data.startswith(b"---") or OKF_KEY.encode() not in data:
        return [], []
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return [], [SyntaxFault(Location(path, 1), "an OKF concept must be UTF-8")]
    header = FRONTMATTER.match(text)
    if header is None:
        if re.search(rf"^{OKF_KEY}:", text, re.MULTILINE):
            return [], [SyntaxFault(Location(path, 1), "missing OKF frontmatter fence")]
        return [], []
    metadata = header[1]
    if OKF_KEY not in metadata:
        return [], []
    return concept_ledger(path, metadata)


# Lock


@dataclass(frozen=True, slots=True)
class Digest:
    sha256: str


@dataclass(frozen=True, slots=True)
class LinesVersion:
    start: int
    end: int
    content: str
    count: int
    first: str
    last: str
    before_count: int
    before: str
    after_count: int
    after: str


type Version = Digest | LinesVersion


@dataclass(frozen=True, slots=True)
class Review:
    """What an author re-read: digests of the normalized passage and of the claim statement."""

    passage: str
    statement: str


@dataclass(frozen=True, slots=True)
class Lock:
    entries: Mapping[ClaimId, Mapping[str, Version]]
    reviews: Mapping[ClaimId, Mapping[str, Review]]


def is_mapping(value: object) -> TypeGuard[Mapping[str, object]]:
    return isinstance(value, Mapping)


def is_list(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def hex_digest(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def counted(value: object, low: int, high: int) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


LINES_FIELDS = {
    "algorithm",
    "start",
    "end",
    "contentHash",
    "selectedLineCount",
    "firstSelectedLineHash",
    "lastSelectedLineHash",
    "precedingContextLineCount",
    "precedingContextHash",
    "followingContextLineCount",
    "followingContextHash",
}


def lines_version(value: Mapping[str, object]) -> LinesVersion | Invalid:
    start, end, count = value.get("start"), value.get("end"), value.get("selectedLineCount")
    before, after = value.get("precedingContextLineCount"), value.get("followingContextLineCount")
    hashes = [
        value.get(name)
        for name in (
            "contentHash",
            "firstSelectedLineHash",
            "lastSelectedLineHash",
            "precedingContextHash",
            "followingContextHash",
        )
    ]
    if (
        set(value) != LINES_FIELDS
        or not counted(start, 1, sys.maxsize)
        or not counted(end, start, sys.maxsize)
        or not counted(count, 1, sys.maxsize)
        or count != end - start + 1
        or not counted(before, 0, CONTEXT_LINES)
        or not counted(after, 0, CONTEXT_LINES)
        or not all(hex_digest(item) for item in hashes)
    ):
        return Invalid("invalid repo-lines-v1 version")
    content, first, last, preceding, following = (str(item) for item in hashes)
    return LinesVersion(
        start, end, content, count, first, last, before, preceding, after, following
    )


def version(value: object) -> Version | Invalid:
    if not is_mapping(value):
        return Invalid("a version is an object")
    match value.get("algorithm"):
        case "sha256" if set(value) == {"algorithm", "sha256"} and hex_digest(value["sha256"]):
            return Digest(value["sha256"])
        case "repo-lines-v1":
            return lines_version(value)
        case _:
            return Invalid("unknown version algorithm")


def lock_entries(value: object) -> dict[ClaimId, dict[str, Version]] | Invalid:
    if not is_mapping(value):
        return Invalid("claims must be an object")
    entries: dict[ClaimId, dict[str, Version]] = {}
    for name, pinned in value.items():
        identifier = claim_id(name)
        if isinstance(identifier, Invalid) or not is_mapping(pinned):
            return Invalid(f"invalid lock entry {name!r}")
        versions: dict[str, Version] = {}
        for text, item in pinned.items():
            parsed = version(item)
            if isinstance(parsed, Invalid):
                return Invalid(f"{name}: {text}: {parsed.detail}")
            if text.startswith("lines ") != isinstance(parsed, LinesVersion):
                return Invalid(f"{name}: {text}: only lines anchors carry repo-lines-v1 versions")
            versions[text] = parsed
        entries[identifier] = versions
    return entries


def review(value: object) -> Review | Invalid:
    if not is_mapping(value) or set(value) != {"passage", "statement"}:
        return Invalid("a review is {passage, statement} SHA-256 digests")
    passage, statement = value["passage"], value["statement"]
    if not hex_digest(passage) or not hex_digest(statement):
        return Invalid("a review is {passage, statement} SHA-256 digests")
    return Review(passage, statement)


def lock_reviews(value: object) -> dict[ClaimId, dict[str, Review]] | Invalid:
    if not is_mapping(value):
        return Invalid("references must be an object")
    reviews: dict[ClaimId, dict[str, Review]] = {}
    for name, bindings in value.items():
        identifier = claim_id(name)
        if isinstance(identifier, Invalid) or not is_mapping(bindings):
            return Invalid(f"invalid reference entry {name!r}")
        recorded: dict[str, Review] = {}
        for key, item in bindings.items():
            parsed = review(item)
            if isinstance(parsed, Invalid):
                return Invalid(f"{name}: {key}: {parsed.detail}")
            recorded[key] = parsed
        reviews[identifier] = recorded
    return reviews


def lock_sections(value: Mapping[str, object]) -> tuple[object, object] | Invalid:
    """Schema 1 locks predate references and read as having reviewed none."""
    schema = value.get("schemaVersion")
    if type(schema) is not int:
        return Invalid(f"expected schemaVersion {LOCK_SCHEMA}")
    match schema:
        case 2 if set(value) == {"schemaVersion", "claims", "references"}:
            return value["claims"], value["references"]
        case 1 if set(value) == {"schemaVersion", "claims"}:
            return value["claims"], dict[str, object]()
        case _:
            return Invalid(f"expected schemaVersion {LOCK_SCHEMA} with claims and references")


def parse_lock(data: bytes | Absent) -> Lock | SyntaxFault:  # noqa: PLR0911 -- one return per lock section
    location = Location(RepoPath(LOCK_NAME), 0)
    if isinstance(data, Absent):
        return Lock({}, {})
    try:
        value: object = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        return SyntaxFault(location, f"unreadable lock: {error}")
    if not is_mapping(value):
        return SyntaxFault(location, "a lock is an object")
    sections = lock_sections(value)
    if isinstance(sections, Invalid):
        return SyntaxFault(location, sections.detail)
    entries = lock_entries(sections[0])
    if isinstance(entries, Invalid):
        return SyntaxFault(location, entries.detail)
    reviews = lock_reviews(sections[1])
    if isinstance(reviews, Invalid):
        return SyntaxFault(location, reviews.detail)
    return Lock(entries, reviews)


def serialize_version(item: Version) -> dict[str, object]:
    match item:
        case Digest(sha256):
            return {"algorithm": "sha256", "sha256": sha256}
        case LinesVersion():
            return {
                "algorithm": "repo-lines-v1",
                "start": item.start,
                "end": item.end,
                "contentHash": item.content,
                "selectedLineCount": item.count,
                "firstSelectedLineHash": item.first,
                "lastSelectedLineHash": item.last,
                "precedingContextLineCount": item.before_count,
                "precedingContextHash": item.before,
                "followingContextLineCount": item.after_count,
                "followingContextHash": item.after,
            }


def serialize_lock(lock: Lock) -> str:
    claims = {
        identifier: {text: serialize_version(item) for text, item in sorted(versions.items())}
        for identifier, versions in sorted(lock.entries.items())
    }
    references = {
        identifier: {
            key: {"passage": item.passage, "statement": item.statement}
            for key, item in sorted(recorded.items())
        }
        for identifier, recorded in sorted(lock.reviews.items())
        if recorded
    }
    document = {"schemaVersion": LOCK_SCHEMA, "claims": claims, "references": references}
    return json.dumps(document, indent=2) + "\n"


# Universe


@dataclass(frozen=True, slots=True)
class Absent:
    path: RepoPath


class Tree(Protocol):
    """A file tree that claims resolve in. Step 6 supplies revision and trial trees."""

    def files(self) -> frozenset[RepoPath]: ...

    def read(self, path: RepoPath) -> bytes | Absent: ...

    def generated(self, path: RepoPath) -> bool: ...

    def links_checked(self, path: RepoPath) -> bool: ...


@dataclass(frozen=True, slots=True)
class WorkingTree:
    root: Path
    paths: frozenset[RepoPath]
    generated_paths: frozenset[RepoPath]
    exempt_paths: frozenset[RepoPath]

    def files(self) -> frozenset[RepoPath]:
        return self.paths

    def read(self, path: RepoPath) -> bytes | Absent:
        if path not in self.paths:
            return Absent(path)
        try:
            return (self.root / path).read_bytes()
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
            return Absent(path)  # any other failure says nothing about the content

    def generated(self, path: RepoPath) -> bool:
        return path in self.generated_paths

    def links_checked(self, path: RepoPath) -> bool:
        return path not in self.exempt_paths


@dataclass(frozen=True, slots=True)
class Skill:
    name: str
    directory: RepoPath


@dataclass(frozen=True, slots=True)
class Plugin:
    name: str
    manifest: RepoPath
    skills: tuple[Skill, ...]


@dataclass(frozen=True, slots=True)
class PluginSet:
    plugins: tuple[Plugin, ...]


@dataclass(frozen=True, slots=True)
class Universe:
    """A tree plus the plugin set that `skill` anchors resolve against."""

    tree: Tree
    plugins: PluginSet


@dataclass(frozen=True, slots=True)
class Unavailable:
    detail: str


class Mark(StrEnum):
    ON = "ON"
    OFF = "OFF"


MARKS = {
    "set": Mark.ON,
    "true": Mark.ON,
    "unset": Mark.OFF,
    "false": Mark.OFF,
    "unspecified": Mark.OFF,
}
LINK_MARKS = {**MARKS, "unspecified": Mark.ON}


def git(root: Path, arguments: Sequence[str], data: bytes = b"") -> bytes | Unavailable:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *arguments], input=data, capture_output=True, check=False
        )
    except OSError as error:
        return Unavailable(f"git is unavailable: {error}")
    if result.returncode != 0:
        return Unavailable(result.stderr.decode(errors="replace").strip() or "git failed")
    return result.stdout


def marked(
    root: Path, paths: frozenset[RepoPath]
) -> tuple[frozenset[RepoPath], frozenset[RepoPath]] | Unavailable:
    output = git(
        root,
        ["check-attr", "-z", "--stdin", GENERATED, LINKS],
        os.fsencode("\0".join(sorted(paths))),
    )
    if isinstance(output, Unavailable):
        return output
    fields = os.fsdecode(output).split("\0")
    generated: set[RepoPath] = set()
    exempt: set[RepoPath] = set()
    for offset in range(0, len(fields) - 2, 3):
        name, attribute, value = fields[offset : offset + 3]
        marks = MARKS if attribute == GENERATED else LINK_MARKS
        if value not in marks:
            return Unavailable(f"{name}: undefined {attribute} value {value!r}")
        if attribute == GENERATED and marks[value] is Mark.ON:
            generated.add(RepoPath(name))
        if attribute == LINKS and marks[value] is Mark.OFF:
            exempt.add(RepoPath(name))
    return frozenset(generated), frozenset(exempt)


def working_tree(root: Path) -> WorkingTree | Unavailable:
    if not root.is_dir():
        return Unavailable(f"no repository at {root}")
    listed = git(root, ["ls-files", "--cached", "--others", "--exclude-standard", "-z"])
    if isinstance(listed, Unavailable):
        return listed
    paths = frozenset(
        RepoPath(name)
        for name in os.fsdecode(listed).split("\0")
        if name and (root / name).is_file()
    )
    marks = marked(root, paths)
    if isinstance(marks, Unavailable):
        return marks
    return WorkingTree(root, paths, *marks)


def plugin(path: RepoPath, data: bytes) -> Plugin | Unavailable:
    try:
        value: object = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return Unavailable(f"unreadable plugin manifest {path}")
    if not is_mapping(value) or not isinstance(value.get("name"), str):
        return Unavailable(f"plugin manifest {path} needs a name")
    entries = value.get("skills", [])
    if not is_list(entries):
        return Unavailable(f"plugin manifest {path} skills must be a list")
    skills: list[Skill] = []
    for entry in entries:
        name = entry.get("name") if is_mapping(entry) else None
        location = entry.get("path") if is_mapping(entry) else None
        directory = repo_path(f"source/{location}") if isinstance(location, str) else None
        if not isinstance(name, str) or not isinstance(directory, str):
            return Unavailable(f"plugin manifest {path} has an invalid skill entry")
        skills.append(Skill(name, directory))
    return Plugin(str(value["name"]), path, tuple(skills))


def plugin_set(tree: Tree) -> PluginSet | Unavailable:
    plugins: list[Plugin] = []
    for path in sorted(tree.files()):
        if PLUGIN_MANIFEST.fullmatch(path) is None:
            continue
        data = tree.read(path)
        parsed = Unavailable(f"missing {path}") if isinstance(data, Absent) else plugin(path, data)
        if isinstance(parsed, Unavailable):
            return parsed
        plugins.append(parsed)
    return PluginSet(tuple(plugins))


def default_universe(root: Path) -> Universe | Unavailable:
    """The working tree under `root` plus every plugin manifest it holds."""
    tree = working_tree(root)
    if isinstance(tree, Unavailable):
        return tree
    plugins = plugin_set(tree)
    if isinstance(plugins, Unavailable):
        return plugins
    return Universe(tree, plugins)


# Loading


@dataclass(frozen=True, slots=True)
class Reference:
    """A Markdown link that cites a declared claim by id, as `[text](AGENTS.claims#ID)`."""

    claim: ClaimId
    source: RepoPath
    line: int
    sections: tuple[str, ...]
    passage: str
    """The whitespace-normalized text of the smallest block that holds the link."""
    beside: tuple[Link, ...]
    """The block's other links, which must not repeat the claim's evidence."""

    @property
    def binding(self) -> str:
        """The lock key of a mention: the page and its innermost enclosing heading."""
        return f"{self.source}#{self.sections[-1]}" if self.sections else self.source


@dataclass(frozen=True, slots=True)
class Loaded:
    claims: tuple[Claim, ...]
    lock: Lock
    references: tuple[Reference, ...]


def claim_targets(claim: Claim) -> Iterator[tuple[ClaimId, int]]:
    for item in claim.edges:
        match item:
            case (
                DependsOn(identifier, line)
                | Pins(ClaimRef(identifier), line)
                | Requires(ClaimRef(identifier), line)
            ):
                yield identifier, line
            case Pins() | Requires():
                continue


def dependencies(claim: Claim) -> tuple[ClaimId, ...]:
    return tuple(item.claim for item in claim.edges if isinstance(item, DependsOn))


def cycles(claims: Mapping[ClaimId, Claim]) -> list[DependencyCycle]:
    found: dict[tuple[ClaimId, ...], DependencyCycle] = {}
    finished: set[ClaimId] = set()

    def visit(identifier: ClaimId, trail: list[ClaimId]) -> None:
        if identifier in trail:
            loop = trail[trail.index(identifier) :]
            turn = loop.index(min(loop))
            canonical = tuple(loop[turn:] + loop[:turn])
            found[canonical] = DependencyCycle(canonical)
            return
        if identifier in finished or identifier not in claims:
            return
        for dependency in dependencies(claims[identifier]):
            visit(dependency, [*trail, identifier])
        finished.add(identifier)

    for identifier in sorted(claims):
        visit(identifier, [])
    return [found[key] for key in sorted(found)]


def validate(claims: list[Claim]) -> list[InputError]:
    problems: list[InputError] = []
    grouped: dict[ClaimId, list[Claim]] = {}
    for claim in claims:
        grouped.setdefault(claim.identifier, []).append(claim)
    problems.extend(
        DuplicateId(identifier, tuple(claim.location for claim in group))
        for identifier, group in sorted(grouped.items())
        if len(group) > 1
    )
    for claim in claims:
        problems.extend(
            UnknownClaim(identifier, Location(claim.location.path, line))
            for identifier, line in claim_targets(claim)
            if identifier not in grouped
        )
    problems.extend(cycles({claim.identifier: claim for claim in claims}))
    return problems


def ledgers(tree: Tree) -> list[RepoPath]:
    return sorted(
        path
        for path in tree.files()
        if PurePosixPath(path).name == LEDGER_NAME and not tree.generated(path)
    )


def load(universe: Universe) -> Loaded | InputErrors:
    """Parse every ledger and the lock into owned values, or name every input error."""
    claims: list[Claim] = []
    problems: list[InputError] = []
    sidecars = ledgers(universe.tree)
    for path in sidecars:
        data = universe.tree.read(path)
        try:
            text = "" if isinstance(data, Absent) else data.decode("utf-8")
        except UnicodeDecodeError:
            problems.append(SyntaxFault(Location(path, 0), "a ledger must be UTF-8"))
            continue
        found, faults = parse_ledger(path, text)
        claims.extend(found)
        problems.extend(faults)
    for path in sorted(universe.tree.files()):
        if not path.endswith(".md") or universe.tree.generated(path):
            continue
        data = universe.tree.read(path)
        if isinstance(data, Absent):
            continue
        found, faults = embedded_ledger(path, data)
        claims.extend(found)
        problems.extend(faults)
    lock = parse_lock(universe.tree.read(RepoPath(LOCK_NAME)))
    if isinstance(lock, SyntaxFault):
        problems.append(lock)
    problems.extend(validate(claims))
    declared: dict[RepoPath, set[ClaimId]] = {path: set() for path in sidecars}
    for claim in claims:
        declared.setdefault(claim.location.path, set[ClaimId]()).add(claim.identifier)
    cited, unresolved = claim_references(universe.tree, declared)
    problems.extend(unresolved)
    if problems or isinstance(lock, SyntaxFault):
        return InputErrors(tuple(problems))
    return Loaded(tuple(sorted(claims, key=lambda claim: claim.identifier)), lock, cited)


def authored_markdown(tree: Tree) -> Iterator[tuple[RepoPath, Page]]:
    """Each Markdown page whose links `check` judges, parsed once."""
    for source in sorted(tree.files()):
        if not markdown(source) or tree.generated(source) or not tree.links_checked(source):
            continue
        data = tree.read(source)
        try:
            text = None if isinstance(data, Absent) else data.decode("utf-8")
        except UnicodeDecodeError:
            # `check` reports the page as an UNREADABLE_SOURCE link finding.
            continue
        if text is not None:
            yield source, page(text)


@dataclass(frozen=True, slots=True)
class SidecarLink:
    """A link whose path names a ledger and whose fragment names a claim."""

    path: str | None
    """The resolved ledger path, or None when the link leaves the tree or misses it."""
    fragment: str


def sidecar_link(
    source: RepoPath, target: str, files: frozenset[RepoPath], folders: frozenset[str]
) -> SidecarLink | None:
    parts = urlsplit(target)
    if parts.scheme or parts.netloc:
        return None
    destination = unquote(parts.path)
    if PurePosixPath(destination).name == LEDGER_NAME and parts.fragment:
        identifier = unquote(parts.fragment)
    elif (destination or source).endswith(".md") and parts.query.startswith(OKF_QUERY):
        identifier = unquote(parts.query.removeprefix(OKF_QUERY))
    else:
        return None
    match follow(source, target, files, folders):
        case Found(path):
            return SidecarLink(path, identifier)
        case Missing() | Outside() | External():
            return SidecarLink(None, identifier)


def claim_references(
    tree: Tree, declared: Mapping[RepoPath, set[ClaimId]]
) -> tuple[tuple[Reference, ...], list[InputError]]:
    files = tree.files()
    folders = directories(files)
    found: list[Reference] = []
    problems: list[InputError] = []
    for source, document in authored_markdown(tree):
        cited = [
            (link, sidecar_link(source, link.target, files, folders)) for link in document.links
        ]
        for link, sidecar in cited:
            if sidecar is None:
                continue
            location = Location(source, link.line)
            ids = None if sidecar.path is None else declared.get(RepoPath(sidecar.path))
            if ids is None:
                problems.append(UnknownSidecar(location, link.target))
                continue
            identifier = claim_id(sidecar.fragment)
            if isinstance(identifier, Invalid) or identifier not in ids:
                problems.append(UnknownClaim(ClaimId(sidecar.fragment), location))
                continue
            span = "".join(document.lines[link.block.start : link.block.end])
            beside = tuple(
                other
                for other, other_sidecar in cited
                if other_sidecar is None and other.block == link.block
            )
            found.append(
                Reference(identifier, source, link.line, link.sections, normalized(span), beside)
            )
    return tuple(found), problems


# Markdown


@dataclass(frozen=True, slots=True)
class Heading:
    level: int
    slug: str
    line: int


@dataclass(frozen=True, slots=True)
class Block:
    """The zero-based, half-open line span of a paragraph, list item, table row, or heading."""

    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Link:
    target: str
    line: int
    block: Block
    sections: tuple[str, ...]
    """Slugs of the headings that enclose the link, outermost first."""


@dataclass(frozen=True, slots=True)
class Page:
    lines: tuple[str, ...]
    headings: tuple[Heading, ...]
    links: tuple[Link, ...]
    anchors: frozenset[str]


def without_frontmatter(text: str) -> str:
    header = FRONTMATTER.match(text)
    if header is None:
        return text
    # Blank lines replace both fences and the metadata, so line numbers stay true.
    return "\n" * header[0].count("\n") + text[header.end() :]


def inline_text(token: Token) -> str:
    return "".join(
        child.content for child in token.children or [] if child.type in {"text", "code_inline"}
    )


def slug(text: str) -> str:
    return re.sub(r"[^\w\- ]", "", text.strip().lower()).replace(" ", "-")


def headings(tokens: list[Token]) -> tuple[Heading, ...]:
    found: list[Heading] = []
    counts: dict[str, int] = {}
    for index, token in enumerate(tokens):
        if token.type != "heading_open" or token.map is None:
            continue
        base = slug(inline_text(tokens[index + 1]))
        count = counts.get(base, 0)
        counts[base] = count + 1
        found.append(
            Heading(int(token.tag[1:]), f"{base}-{count}" if count else base, token.map[0])
        )
    return tuple(found)


BLOCK_OPENERS = frozenset({"paragraph_open", "list_item_open", "tr_open"})
BLOCK_CLOSERS = frozenset({"paragraph_close", "list_item_close", "tr_close"})


def lineage(found: Sequence[Heading], line: int) -> tuple[Heading, ...]:
    """The headings whose sections contain zero-based `line`, outermost first."""
    chain: list[Heading] = []
    for heading in found:
        if heading.line > line:
            break
        while chain and chain[-1].level >= heading.level:
            _ = chain.pop()
        chain.append(heading)
    return tuple(chain)


def links(tokens: list[Token], found: Sequence[Heading]) -> tuple[Link, ...]:
    result: list[Link] = []
    blocks: list[Block] = []
    for token in tokens:
        if token.type in BLOCK_OPENERS:
            outer = blocks[-1] if blocks else Block(0, 0)
            blocks.append(outer if token.map is None else Block(token.map[0], token.map[1]))
            continue
        if token.type in BLOCK_CLOSERS:
            _ = blocks.pop()
            continue
        if token.type != "inline" or token.map is None:
            continue
        line = token.map[0] + 1
        block = blocks[-1] if blocks else Block(token.map[0], token.map[1])
        sections = tuple(heading.slug for heading in lineage(found, token.map[0]))
        pending = list(token.children or [])
        while pending:
            child = pending.pop(0)
            result.extend(
                Link(value, line, block, sections)
                for key in ("href", "src")
                if isinstance(value := child.attrGet(key), str)
            )
            pending[:0] = child.children or []
    return tuple(result)


def page(text: str) -> Page:
    tokens = MarkdownIt("commonmark").enable("table").parse(without_frontmatter(text))
    found = headings(tokens)
    explicit = {
        match.group(1)
        for token in tokens
        if token.type == "html_block"
        for match in HTML_ANCHOR.finditer(token.content)
    } | {
        match.group(1)
        for token in tokens
        if token.type == "inline"
        for child in token.children or []
        if child.type == "html_inline"
        for match in HTML_ANCHOR.finditer(child.content)
    }
    return Page(
        tuple(source_lines(text)),
        found,
        links(tokens, found),
        frozenset({heading.slug for heading in found} | explicit),
    )


def section_end(document: Page, heading: Heading) -> int:
    """The zero-based line after the section, which includes its subsections."""
    return next(
        (
            later.line
            for later in document.headings
            if later.line > heading.line and later.level <= heading.level
        ),
        len(document.lines),
    )


def section(document: Page, wanted: str) -> str | None:
    for heading in document.headings:
        if heading.slug == wanted:
            return "".join(document.lines[heading.line : section_end(document, heading)])
    return None


# Resolution


class BrokenReason(StrEnum):
    MISSING = "MISSING"
    AMBIGUOUS = "AMBIGUOUS"
    UNSUPPORTED = "UNSUPPORTED"
    UNREADABLE = "UNREADABLE"


@dataclass(frozen=True, slots=True)
class Unresolved:
    reason: BrokenReason
    detail: str


@dataclass(frozen=True, slots=True)
class Current:
    version: Version


@dataclass(frozen=True, slots=True)
class Relocated:
    version: LinesVersion


@dataclass(frozen=True, slots=True)
class Changed:
    version: Version


@dataclass(frozen=True, slots=True)
class Unconfirmed:
    version: Version


type Observation = Current | Relocated | Changed | Unconfirmed | Unresolved


@dataclass(frozen=True, slots=True)
class Exists:
    """The anchor resolves; `requires` asks nothing more."""


@dataclass(frozen=True, slots=True)
class Document:
    value: object


def sha256(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def _no_pages() -> dict[RepoPath, Page | Unresolved]:
    return {}


def tree_text(tree: Tree, path: RepoPath) -> str | Unresolved:
    data = tree.read(path)
    if isinstance(data, Absent):
        return Unresolved(BrokenReason.MISSING, f"{path} is not in the universe")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return Unresolved(BrokenReason.UNREADABLE, f"{path} is not UTF-8")


@dataclass(slots=True)
class Resolver:
    """Resolves anchors in one universe, parsing each Markdown file at most once."""

    universe: Universe
    statements: Mapping[ClaimId, str]
    pages: dict[RepoPath, Page | Unresolved] = field(default_factory=_no_pages)

    def text(self, path: RepoPath) -> str | Unresolved:
        return tree_text(self.universe.tree, path)

    def page(self, path: RepoPath) -> Page | Unresolved:
        if path not in self.pages:
            text = self.text(path)
            self.pages[path] = text if isinstance(text, Unresolved) else page(text)
        return self.pages[path]

    def section(self, path: RepoPath, wanted: str) -> str | Unresolved:
        document = self.page(path)
        if isinstance(document, Unresolved):
            return document
        found = section(document, wanted)
        if found is None:
            return Unresolved(BrokenReason.MISSING, f"{path} has no section #{wanted}")
        return found

    def structured(self, path: RepoPath, tokens: tuple[str, ...]) -> Document | Unresolved:
        text = self.text(path)
        if isinstance(text, Unresolved):
            return text
        parsed = structured(path, text)
        if isinstance(parsed, Unresolved):
            return parsed
        return walk(parsed, tokens, path)

    def skill(self, wanted: SkillAnchor) -> Skill | Unresolved:
        for candidate in self.universe.plugins.plugins:
            if candidate.name != wanted.plugin:
                continue
            for skill in candidate.skills:
                if skill.name == wanted.name:
                    return skill
            return Unresolved(BrokenReason.MISSING, f"{wanted.plugin} has no skill {wanted.name}")
        return Unresolved(BrokenReason.MISSING, f"plugin {wanted.plugin} is not in the universe")

    def file(self, path: RepoPath) -> Digest | Unresolved:
        data = self.universe.tree.read(path)
        if isinstance(data, Absent):
            return Unresolved(BrokenReason.MISSING, f"{path} is not in the universe")
        return Digest(sha256(data))

    def span(self, wanted: LinesAnchor) -> Digest | Unresolved:
        text = self.text(wanted.path)
        if isinstance(text, Unresolved):
            return text
        source = source_lines(text)
        if wanted.end > len(source):
            return Unresolved(BrokenReason.MISSING, f"{wanted.path} has {len(source)} lines")
        return Digest(sha256("".join(source[wanted.start - 1 : wanted.end])))

    def symbol(self, path: RepoPath, name: str) -> Digest | Unresolved:
        suffix = PurePosixPath(path).suffix
        grammar = GRAMMARS.get(suffix)
        if grammar is None:
            supported = ", ".join(GRAMMARS)
            detail = f"symbol anchors read {supported}, not {suffix or 'a file without a suffix'}"
            return Unresolved(BrokenReason.UNSUPPORTED, detail)
        text = self.text(path)
        if isinstance(text, Unresolved):
            return text
        found = declarations(path, text, grammar)
        return found if isinstance(found, Unresolved) else declared(path, name, found)

    def skill_text(self, wanted: SkillAnchor) -> Digest | Unresolved:
        found = self.skill(wanted)
        if isinstance(found, Unresolved):
            return found
        return self.file(RepoPath(f"{found.directory}/SKILL.md"))

    def digest(self, wanted: Target) -> Digest | Unresolved:  # noqa: PLR0911 -- one return per closed target kind
        match wanted:
            case FileAnchor(path):
                return self.file(path)
            case LinesAnchor():
                return self.span(wanted)
            case KeyAnchor(path, tokens):
                value = self.structured(path, tokens)
                return value if isinstance(value, Unresolved) else canonical(value)
            case KeysAnchor(path, tokens):
                value = self.structured(path, tokens)
                return value if isinstance(value, Unresolved) else key_set(value)
            case HeadingAnchor(path, wanted_slug):
                text = self.section(path, wanted_slug)
                return text if isinstance(text, Unresolved) else Digest(sha256(text))
            case SymbolAnchor(path, name):
                return self.symbol(path, name)
            case SkillAnchor():
                return self.skill_text(wanted)
            case ClaimRef(identifier):
                return Digest(sha256(normalized(self.statements[identifier])))

    def requirement(self, wanted: Target) -> Exists | Unresolved:
        match wanted:
            case SkillAnchor():
                found = self.skill(wanted)
                return found if isinstance(found, Unresolved) else Exists()
            case ClaimRef():
                return Exists()
            case (
                FileAnchor()
                | LinesAnchor()
                | KeyAnchor()
                | KeysAnchor()
                | HeadingAnchor()
                | SymbolAnchor()
            ):
                measured = self.digest(wanted)
                return measured if isinstance(measured, Unresolved) else Exists()

    def observe(self, wanted: Target, attested: Version | None) -> Observation:
        if isinstance(wanted, LinesAnchor):
            text = self.text(wanted.path)
            if isinstance(text, Unresolved):
                return text
            # `parse_lock` pairs every `lines` entry with a repo-lines-v1 version.
            prior = attested if isinstance(attested, LinesVersion) else None
            return relocate(wanted, source_lines(text), prior)
        measured = self.digest(wanted)
        if isinstance(measured, Unresolved):
            return measured
        if attested is None:
            return Unconfirmed(measured)
        return Current(attested) if attested == measured else Changed(measured)


def resolve(wanted: Anchor, universe: Universe) -> Exists | Unresolved:
    """Whether an anchor exists in a universe: the `requires` relation outside any ledger.

    Evaluation tooling passes the universe under test, such as a trial's checkout.
    """
    return Resolver(universe, {}).requirement(wanted)


def structured(path: RepoPath, text: str) -> Document | Unresolved:
    suffix = PurePosixPath(path).suffix
    try:
        match suffix:
            case ".json":
                return Document(json.loads(text))
            case ".toml":
                return Document(tomllib.loads(text))
            case ".yaml" | ".yml":
                return Document(yaml.safe_load(text))
            case _:
                return Unresolved(BrokenReason.UNSUPPORTED, "key anchors read JSON, TOML, or YAML")
    except (json.JSONDecodeError, tomllib.TOMLDecodeError, yaml.YAMLError) as error:
        return Unresolved(BrokenReason.UNREADABLE, f"{path}: {error}")


def walk(document: Document, tokens: tuple[str, ...], path: RepoPath) -> Document | Unresolved:
    value = document.value
    for depth, token in enumerate(tokens):
        if is_mapping(value) and token in value:
            value = value[token]
        elif is_list(value) and INDEX.fullmatch(token) and int(token) < len(value):
            value = value[int(token)]
        else:
            where = "/".join(tokens[: depth + 1])
            return Unresolved(BrokenReason.MISSING, f"{path} has no value at /{where}")
    return Document(value)


def scalar(value: object) -> str:
    if isinstance(value, date | time):
        return value.isoformat()
    message = f"no canonical form for {type(value).__name__}"
    raise TypeError(message)


def canonical(document: Document) -> Digest | Unresolved:
    try:
        text = json.dumps(
            document.value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            default=scalar,
        )
    except (TypeError, ValueError) as error:
        return Unresolved(BrokenReason.UNREADABLE, str(error))
    return Digest(sha256(text))


def key_set(document: Document) -> Digest | Unresolved:
    if not is_mapping(document.value):
        return Unresolved(BrokenReason.UNSUPPORTED, "keys anchors need a mapping")
    return Digest(sha256(json.dumps(sorted(str(key) for key in document.value))))


# Symbols: a top-level declaration's source text, found by name


class Grammar(StrEnum):
    PYTHON = "python"
    TYPESCRIPT = "typescript"
    JAVASCRIPT = "javascript"
    KOTLIN = "kotlin"


GRAMMARS: Mapping[str, Grammar] = {
    ".py": Grammar.PYTHON,
    ".ts": Grammar.TYPESCRIPT,
    ".mts": Grammar.TYPESCRIPT,
    ".mjs": Grammar.JAVASCRIPT,
    ".js": Grammar.JAVASCRIPT,
    ".kt": Grammar.KOTLIN,
}

# TypeScript and JavaScript declarations whose `name` field names them.
NAMED_SCRIPT_DECLARATIONS = frozenset(
    {
        "abstract_class_declaration",
        "class_declaration",
        "enum_declaration",
        "function_declaration",
        "function_signature",
        "generator_function_declaration",
        "interface_declaration",
        "internal_module",
        "module",
        "type_alias_declaration",
    }
)
SCRIPT_VARIABLES = frozenset({"lexical_declaration", "variable_declaration"})
# Wrappers whose single declaration carries the name.
SCRIPT_WRAPPERS = frozenset({"ambient_declaration", "expression_statement"})
# Kotlin declarations name themselves with their first child of this kind.
KOTLIN_NAMES = {
    "class_declaration": "type_identifier",
    "object_declaration": "type_identifier",
    "type_alias": "type_identifier",
    "function_declaration": "simple_identifier",
}


@dataclass(frozen=True, slots=True)
class Declaration:
    name: str
    text: str


def python_names(statement: ast.stmt) -> tuple[str, ...]:
    match statement:
        case ast.FunctionDef(name=name) | ast.AsyncFunctionDef(name=name) | ast.ClassDef(name=name):
            return (name,)
        case ast.TypeAlias(name=ast.Name(id=name)) | ast.AnnAssign(target=ast.Name(id=name)):
            return (name,)
        case ast.Assign(targets=targets):
            return tuple(
                item.id
                for target in targets
                for item in (target.elts if isinstance(target, ast.Tuple | ast.List) else (target,))
                if isinstance(item, ast.Name)
            )
        case _:
            return ()


def python_declarations(path: RepoPath, text: str) -> tuple[Declaration, ...] | Unresolved:
    try:
        module = ast.parse(text, filename=path)
    except (SyntaxError, ValueError) as error:
        return Unresolved(BrokenReason.UNREADABLE, f"{path} does not parse as Python: {error}")
    source = source_lines(text)
    found: list[Declaration] = []
    for statement in module.body:
        decorators = getattr(statement, "decorator_list", ())
        start = min([statement.lineno, *(item.lineno for item in decorators)])
        end = statement.end_lineno or statement.lineno
        body = "".join(source[start - 1 : end])
        found.extend(Declaration(name, body) for name in python_names(statement))
    return tuple(found)


def first_child(node: SgNode, kind: str) -> SgNode | None:
    return next((child for child in node.children() if child.kind() == kind), None)


def script_names(node: SgNode) -> tuple[str, ...]:
    kind = node.kind()
    if kind in NAMED_SCRIPT_DECLARATIONS:
        name = node.field("name")
        return () if name is None else (name.text(),)
    if kind in SCRIPT_VARIABLES:
        return tuple(
            name.text()
            for declarator in node.children()
            if declarator.kind() == "variable_declarator"
            and (name := declarator.field("name")) is not None
            and name.kind() == "identifier"
        )
    if kind == "export_statement":
        declaration = node.field("declaration")
        return () if declaration is None else script_names(declaration)
    if kind in SCRIPT_WRAPPERS:
        return tuple(name for child in node.named_children() for name in script_names(child))
    return ()


def kotlin_names(node: SgNode) -> tuple[str, ...]:
    kind = node.kind()
    if kind in KOTLIN_NAMES:
        name = first_child(node, KOTLIN_NAMES[kind])
        return () if name is None else (name.text(),)
    if kind != "property_declaration":
        return ()
    variables = first_child(node, "multi_variable_declaration") or node
    return tuple(
        name.text()
        for variable in variables.children()
        if variable.kind() == "variable_declaration"
        and (name := first_child(variable, "simple_identifier")) is not None
    )


def tree_declarations(text: str, grammar: Grammar) -> tuple[Declaration, ...]:
    names = kotlin_names if grammar is Grammar.KOTLIN else script_names
    return tuple(
        Declaration(name, statement.text())
        for statement in SgRoot(text, grammar.value).root().children()
        for name in names(statement)
    )


def declarations(
    path: RepoPath, text: str, grammar: Grammar
) -> tuple[Declaration, ...] | Unresolved:
    match grammar:
        case Grammar.PYTHON:
            return python_declarations(path, text)
        case Grammar.TYPESCRIPT | Grammar.JAVASCRIPT | Grammar.KOTLIN:
            return tree_declarations(text, grammar)


def declared(path: RepoPath, name: str, found: tuple[Declaration, ...]) -> Digest | Unresolved:
    matches = [item for item in found if item.name == name]
    if not matches:
        return Unresolved(BrokenReason.MISSING, f"{path} declares no top-level {name}")
    if len(matches) > 1:
        detail = f"{path} declares top-level {name} {len(matches)} times"
        return Unresolved(BrokenReason.AMBIGUOUS, detail)
    return Digest(sha256(matches[0].text))


# repo-lines-v1 relocation, ported from OpenWiki 0.9.0


def lines_at(source: Sequence[str], start: int, end: int) -> LinesVersion:
    """Version the zero-based half-open span [start, end)."""
    before = max(0, start - CONTEXT_LINES)
    after = min(len(source), end + CONTEXT_LINES)
    return LinesVersion(
        start + 1,
        end,
        sha256("".join(source[start:end])),
        end - start,
        sha256(source[start]),
        sha256(source[end - 1]),
        start - before,
        sha256("".join(source[before:start])),
        after - end,
        sha256("".join(source[end:after])),
    )


def context_matches(source: Sequence[str], start: int, end: int, prior: LinesVersion) -> bool:
    preceding = (
        start == 0
        if prior.before_count == 0
        else start >= prior.before_count
        and sha256("".join(source[start - prior.before_count : start])) == prior.before
    )
    following = (
        end == len(source)
        if prior.after_count == 0
        else end + prior.after_count <= len(source)
        and sha256("".join(source[end : end + prior.after_count])) == prior.after
    )
    return preceding and following


def unchanged_span(
    source: Sequence[str], hint: tuple[int, int] | None, prior: LinesVersion
) -> tuple[int, int] | None:
    if (
        hint is not None
        and hint[1] - hint[0] == prior.count
        and sha256("".join(source[hint[0] : hint[1]])) == prior.content
    ):
        return hint
    hashes = [sha256(line) for line in source]
    matching = [
        (start, start + prior.count)
        for start in range(len(source) - prior.count + 1)
        if hashes[start] == prior.first
        and hashes[start + prior.count - 1] == prior.last
        and sha256("".join(source[start : start + prior.count])) == prior.content
    ]
    if len(matching) == 1:
        return matching[0]
    bracketed = [span for span in matching if context_matches(source, *span, prior)]
    return bracketed[0] if len(bracketed) == 1 else None


def boundaries(source: Sequence[str], count: int, digest: str, *, before: bool) -> list[int]:
    if count == 0:
        return [0 if before else len(source)]
    return [
        start + count if before else start
        for start in range(len(source) - count + 1)
        if sha256("".join(source[start : start + count])) == digest
    ]


def changed_span(source: Sequence[str], prior: LinesVersion) -> tuple[int, int] | None:
    starts = boundaries(source, prior.before_count, prior.before, before=True)
    ends = boundaries(source, prior.after_count, prior.after, before=False)
    spans = [(start, end) for start in starts for end in ends if end > start]
    return spans[0] if len(spans) == 1 else None


def relocate(wanted: LinesAnchor, source: Sequence[str], prior: LinesVersion | None) -> Observation:
    start, end = (wanted.start, wanted.end) if prior is None else (prior.start, prior.end)
    hint = (start - 1, end) if end <= len(source) else None
    if prior is None:
        if hint is None:
            return Unresolved(BrokenReason.MISSING, f"{wanted.path} has {len(source)} lines")
        return Unconfirmed(lines_at(source, *hint))
    unchanged = unchanged_span(source, hint, prior)
    if unchanged is not None:
        return Current(prior) if unchanged == hint else Relocated(lines_at(source, *unchanged))
    changed = changed_span(source, prior)
    if changed is None:
        return Unresolved(BrokenReason.AMBIGUOUS, "no unique span between unchanged context")
    return Changed(lines_at(source, *changed))


# Judgment


class State(StrEnum):
    VALID = "VALID"
    DETACHED = "DETACHED"
    BROKEN = "BROKEN"
    STALE = "STALE"
    SUSPECT = "SUSPECT"


PRECEDENCE = (State.DETACHED, State.BROKEN, State.STALE, State.SUSPECT)


class DetachReason(StrEnum):
    SECTION_MISSING = "SECTION_MISSING"
    STATEMENT_ABSENT = "STATEMENT_ABSENT"
    """The host section holds neither the statement nor a reference to the claim."""
    REFERENCE_REMOVED = "REFERENCE_REMOVED"
    """A reviewed mention's reference is gone from its section."""


class StaleReason(StrEnum):
    CHANGED = "CHANGED"
    UNCONFIRMED = "UNCONFIRMED"


class PassageReason(StrEnum):
    """Why a referencing passage needs another review."""

    PASSAGE_CHANGED = "PASSAGE_CHANGED"
    STATEMENT_CHANGED = "STATEMENT_CHANGED"
    UNREVIEWED = "UNREVIEWED"


@dataclass(frozen=True, slots=True)
class Detached:
    reason: DetachReason


@dataclass(frozen=True, slots=True)
class Broken:
    relation: Relation
    target: str
    reason: BrokenReason
    detail: str


@dataclass(frozen=True, slots=True)
class Stale:
    target: str
    reason: StaleReason


@dataclass(frozen=True, slots=True)
class StalePassage:
    """A host binding or mention whose passage or claim statement changed since review."""

    binding: str
    reason: PassageReason


@dataclass(frozen=True, slots=True)
class Suspect:
    dependency: ClaimId
    dependency_state: State


type Cause = Detached | Broken | Stale | StalePassage | Suspect


def cause_state(cause: Cause) -> State:
    match cause:
        case Detached():
            return State.DETACHED
        case Broken():
            return State.BROKEN
        case Stale() | StalePassage():
            return State.STALE
        case Suspect():
            return State.SUSPECT


@dataclass(frozen=True, slots=True)
class Relocation:
    target: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Attestable:
    versions: Mapping[str, Version]
    reviews: Mapping[str, Review]
    """The current review of the reference-bound host and of every mention."""


@dataclass(frozen=True, slots=True)
class Unattestable:
    """The claim is detached or broken, so `confirm` has nothing it may record."""


@dataclass(frozen=True, slots=True)
class Verdict:
    claim: Claim
    state: State
    causes: tuple[Cause, ...]
    relocations: tuple[Relocation, ...]
    attestation: Attestable | Unattestable


@dataclass(frozen=True, slots=True)
class Own:
    causes: tuple[Cause, ...]
    relocations: tuple[Relocation, ...]
    versions: Mapping[str, Version]


@dataclass(frozen=True, slots=True)
class Bound:
    """The references to one claim in one binding, and the review they would record now."""

    key: str
    references: tuple[Reference, ...]
    review: Review


@dataclass(frozen=True, slots=True)
class Bindings:
    host: Bound | None
    """The host section's references; None when only the verbatim statement can bind it."""
    mentions: tuple[Bound, ...]


def bound(key: str, references: Sequence[Reference], statement: str) -> Bound:
    passage = " ".join(dict.fromkeys(reference.passage for reference in references))
    return Bound(key, tuple(references), Review(sha256(passage), statement))


def hosted(claim: Claim, reference: Reference) -> bool:
    return reference.source == claim.host.path and claim.host.slug in reference.sections


def bind(loaded: Loaded) -> dict[ClaimId, Bindings]:
    """Group each claim's references into its host binding and one mention per section."""
    cited: dict[ClaimId, list[Reference]] = {}
    for reference in loaded.references:
        cited.setdefault(reference.claim, []).append(reference)
    result: dict[ClaimId, Bindings] = {}
    for claim in loaded.claims:
        statement = sha256(normalized(claim.statement))
        mine = cited.get(claim.identifier, [])
        inside = [reference for reference in mine if hosted(claim, reference)]
        outside: dict[str, list[Reference]] = {}
        for reference in mine:
            if not hosted(claim, reference):
                outside.setdefault(reference.binding, []).append(reference)
        result[claim.identifier] = Bindings(
            bound(host_text(claim.host), inside, statement) if inside else None,
            tuple(bound(key, group, statement) for key, group in sorted(outside.items())),
        )
    return result


def freshness(binding: Bound, recorded: Review | None) -> list[Cause]:
    if recorded is None:
        return [StalePassage(binding.key, PassageReason.UNREVIEWED)]
    causes: list[Cause] = []
    if recorded.passage != binding.review.passage:
        causes.append(StalePassage(binding.key, PassageReason.PASSAGE_CHANGED))
    if recorded.statement != binding.review.statement:
        causes.append(StalePassage(binding.key, PassageReason.STATEMENT_CHANGED))
    return causes


def host_causes(
    resolver: Resolver, claim: Claim, host: Bound | None, reviewed: Mapping[str, Review]
) -> list[Cause]:
    text = resolver.section(claim.host.path, claim.host.slug)
    if isinstance(text, Unresolved):
        return [Detached(DetachReason.SECTION_MISSING)]
    if host is not None:
        return freshness(host, reviewed.get(host.key))
    if normalized(claim.statement) not in normalized(text):
        return [Detached(DetachReason.STATEMENT_ABSENT)]
    return []


def _no_relocations() -> list[Relocation]:
    return []


def _no_versions() -> dict[str, Version]:
    return {}


@dataclass(slots=True)
class Tally:
    causes: list[Cause]
    relocations: list[Relocation] = field(default_factory=_no_relocations)
    versions: dict[str, Version] = field(default_factory=_no_versions)

    def pin(self, text: str, observed: Observation) -> None:
        match observed:
            case Unresolved(reason, detail):
                self.causes.append(Broken(Relation.PINS, text, reason, detail))
            case Current(fresh):
                self.versions[text] = fresh
            case Relocated(fresh):
                self.versions[text] = fresh
                self.relocations.append(Relocation(text, fresh.start, fresh.end))
            case Changed(fresh):
                self.versions[text] = fresh
                self.causes.append(Stale(text, StaleReason.CHANGED))
            case Unconfirmed(fresh):
                self.versions[text] = fresh
                self.causes.append(Stale(text, StaleReason.UNCONFIRMED))


def own(
    resolver: Resolver,
    claim: Claim,
    attested: Mapping[str, Version],
    host: Bound | None,
    reviewed: Mapping[str, Review],
) -> Own:
    tally = Tally(host_causes(resolver, claim, host, reviewed))
    for item in claim.edges:
        match item:
            case Requires(wanted):
                found = resolver.requirement(wanted)
                if isinstance(found, Unresolved):
                    tally.causes.append(
                        Broken(Relation.REQUIRES, describe(wanted), found.reason, found.detail)
                    )
            case Pins(wanted):
                text = describe(wanted)
                tally.pin(text, resolver.observe(wanted, attested.get(text)))
            case DependsOn():
                continue
    return Own(tuple(tally.causes), tuple(tally.relocations), tally.versions)


def headline(causes: Iterable[Cause]) -> State:
    present = {cause_state(cause) for cause in causes}
    return next((candidate for candidate in PRECEDENCE if candidate in present), State.VALID)


def ordered(causes: Iterable[Cause]) -> tuple[Cause, ...]:
    return tuple(sorted(causes, key=lambda cause: PRECEDENCE.index(cause_state(cause))))


def verdicts(
    loaded: Loaded, resolver: Resolver, bindings: Mapping[ClaimId, Bindings]
) -> tuple[Verdict, ...]:
    """Judge every claim. Ledger input errors were already excluded by `load`."""
    claims = {claim.identifier: claim for claim in loaded.claims}
    judged: dict[ClaimId, Verdict] = {}

    def judge_claim(identifier: ClaimId) -> Verdict:
        if identifier in judged:
            return judged[identifier]
        claim = claims[identifier]
        bound_here = bindings[identifier]
        mine = own(
            resolver,
            claim,
            loaded.lock.entries.get(identifier, {}),
            bound_here.host,
            loaded.lock.reviews.get(identifier, {}),
        )
        suspects = [
            Suspect(dependency, upstream.state)
            for dependency in dependencies(claim)
            if (upstream := judge_claim(dependency)).state is not State.VALID
        ]
        causes = ordered((*mine.causes, *suspects))
        present = () if bound_here.host is None else (bound_here.host,)
        reviews = {item.key: item.review for item in (*present, *bound_here.mentions)}
        attestation = (
            Unattestable()
            if any(isinstance(cause, Detached | Broken) for cause in causes)
            else Attestable(mine.versions, reviews)
        )
        judged[identifier] = Verdict(claim, headline(causes), causes, mine.relocations, attestation)
        return judged[identifier]

    return tuple(judge_claim(identifier) for identifier in sorted(claims))


@dataclass(frozen=True, slots=True)
class MentionVerdict:
    """A claim's references in one section outside its host, judged like a claim."""

    claim: ClaimId
    binding: str
    state: State
    causes: tuple[Cause, ...]
    review: Review | None
    """What `confirm` would record now; None once the reference is gone."""


def binding_path(key: str) -> str:
    return key.partition("#")[0]


def mention_verdicts(
    loaded: Loaded, bindings: Mapping[ClaimId, Bindings], judged: Sequence[Verdict]
) -> tuple[MentionVerdict, ...]:
    found: list[MentionVerdict] = []
    for verdict in judged:
        identifier = verdict.claim.identifier
        reviewed = loaded.lock.reviews.get(identifier, {})
        upstream: list[Cause] = (
            [] if verdict.state is State.VALID else [Suspect(identifier, verdict.state)]
        )
        current = {item.key: item for item in bindings[identifier].mentions}
        removed = sorted(set(reviewed) - set(current) - {host_text(verdict.claim.host)})
        for key in sorted({*current, *removed}):
            item = current.get(key)
            own_causes = (
                [Detached(DetachReason.REFERENCE_REMOVED)]
                if item is None
                else freshness(item, reviewed.get(key))
            )
            causes = ordered((*own_causes, *upstream))
            review_now = None if item is None else item.review
            found.append(MentionVerdict(identifier, key, headline(causes), causes, review_now))
    return tuple(found)


@dataclass(frozen=True, slots=True)
class DuplicateReference:
    """A referencing passage that also links one of the claim's evidence paths directly."""

    claim: ClaimId
    source: RepoPath
    line: int
    target: str


def evidence_paths(universe: Universe, claim: Claim) -> frozenset[str]:
    return frozenset(
        path for _, wanted in evidence_anchors(claim) for path in target_paths(universe, wanted)
    )


def duplicate_references(
    loaded: Loaded, universe: Universe, bindings: Mapping[ClaimId, Bindings]
) -> tuple[DuplicateReference, ...]:
    files = universe.tree.files()
    folders = directories(files)
    found: dict[DuplicateReference, None] = {}
    for claim in loaded.claims:
        evidence = evidence_paths(universe, claim)
        bound_here = bindings[claim.identifier]
        present = () if bound_here.host is None else (bound_here.host,)
        for item in (*present, *bound_here.mentions):
            for reference in item.references:
                for link in reference.beside:
                    match follow(reference.source, link.target, files, folders):
                        case Found(path) if any(
                            path == each or path.startswith(each + "/") for each in evidence
                        ):
                            duplicate = DuplicateReference(
                                claim.identifier, reference.source, link.line, link.target
                            )
                            found[duplicate] = None
                        case Found() | External() | Outside() | Missing():
                            continue
    return tuple(found)


class LinkKind(StrEnum):
    MISSING_TARGET = "MISSING_TARGET"
    MISSING_ANCHOR = "MISSING_ANCHOR"
    OUTSIDE_REPOSITORY = "OUTSIDE_REPOSITORY"
    UNREADABLE_SOURCE = "UNREADABLE_SOURCE"


@dataclass(frozen=True, slots=True)
class LinkFinding:
    kind: LinkKind
    source: RepoPath
    line: int
    target: str


@dataclass(frozen=True, slots=True)
class External:
    """A link with a scheme or host, which no tree resolves."""


@dataclass(frozen=True, slots=True)
class Outside:
    """A link that leaves the repository."""


@dataclass(frozen=True, slots=True)
class Missing:
    """A link whose target path is not in the tree."""


@dataclass(frozen=True, slots=True)
class Found:
    path: str
    fragment: str


type Destination = External | Outside | Missing | Found


def directories(files: frozenset[RepoPath]) -> frozenset[str]:
    return frozenset(
        {""}
        | {
            str(PurePosixPath(name).parents[depth])
            for name in files
            for depth in range(len(PurePosixPath(name).parents) - 1)
        }
    )


def follow(
    source: RepoPath, link: str, files: frozenset[RepoPath], folders: frozenset[str]
) -> Destination:
    parts = urlsplit(link)
    if parts.scheme or parts.netloc:
        return External()
    path, fragment = unquote(parts.path), unquote(parts.fragment)
    if not path:
        return Found(source, fragment)
    joined = (
        path.lstrip("/")
        if path.startswith("/")
        else posixpath.join(posixpath.dirname(source), path)
    )
    resolved = posixpath.normpath(joined) if joined else "."
    if resolved == ".." or resolved.startswith("../"):
        return Outside()
    resolved = "" if resolved == "." else resolved
    if resolved in files or resolved in folders:
        return Found(resolved, fragment)
    return Missing()


def markdown(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in {".md", ".markdown"}


def link_findings(resolver: Resolver) -> tuple[LinkFinding, ...]:
    tree = resolver.universe.tree
    files = tree.files()
    folders = directories(files)
    findings: list[LinkFinding] = []
    for source in sorted(files):
        if not markdown(source) or tree.generated(source) or not tree.links_checked(source):
            continue
        document = resolver.page(source)
        if isinstance(document, Unresolved):
            findings.append(LinkFinding(LinkKind.UNREADABLE_SOURCE, source, 0, document.detail))
            continue
        for link in document.links:
            kind = link_kind(resolver, follow(source, link.target, files, folders), files)
            if kind is not None:
                findings.append(LinkFinding(kind, source, link.line, link.target))
    return tuple(findings)


def link_kind(
    resolver: Resolver, destination: Destination, files: frozenset[RepoPath]
) -> LinkKind | None:
    match destination:
        case External():
            return None
        case Outside():
            return LinkKind.OUTSIDE_REPOSITORY
        case Missing():
            return LinkKind.MISSING_TARGET
        case Found(path, fragment):
            if not fragment or not markdown(path) or path not in files:
                return None
            document = resolver.page(RepoPath(path))
            if isinstance(document, Unresolved) or fragment not in document.anchors:
                return LinkKind.MISSING_ANCHOR
            return None


@dataclass(frozen=True, slots=True)
class Unreachable:
    host: RepoPath
    claims: tuple[ClaimId, ...]


def reachable(resolver: Resolver) -> frozenset[RepoPath]:
    files = resolver.universe.tree.files()
    folders = directories(files)
    root = RepoPath(ROOT_HOST)
    reached: set[RepoPath] = set()
    pending = [root] if root in files else []
    while pending:
        current = pending.pop()
        if current in reached:
            continue
        reached.add(current)
        document = resolver.page(current)
        if isinstance(document, Unresolved):
            continue
        for link in document.links:
            match follow(current, link.target, files, folders):
                case Found(path) if markdown(path) and path in files:
                    pending.append(RepoPath(path))
                case Found() | External() | Outside() | Missing():
                    continue
    return frozenset(reached)


def unreachable_hosts(resolver: Resolver, claims: Sequence[Claim]) -> tuple[Unreachable, ...]:
    reached = reachable(resolver)
    hosts: dict[RepoPath, list[ClaimId]] = {}
    for claim in claims:
        # A standalone OKF bundle does not require an AGENTS.md entry point.
        if (
            claim.location.path == claim.host.path
            and RepoPath(ROOT_HOST) not in resolver.universe.tree.files()
        ):
            continue
        if claim.host.path not in reached:
            hosts.setdefault(claim.host.path, []).append(claim.identifier)
    return tuple(Unreachable(host, tuple(names)) for host, names in sorted(hosts.items()))


@dataclass(frozen=True, slots=True)
class Orphan:
    claim: ClaimId
    target: str


def unused_review(claim: Claim | None, key: str, bindings: Bindings | None) -> bool:
    """A recorded review no binding can use: its claim is gone, or its host binds verbatim."""
    if claim is None or bindings is None:
        return True
    return key == host_text(claim.host) and bindings.host is None


def orphans(loaded: Loaded, bindings: Mapping[ClaimId, Bindings]) -> tuple[Orphan, ...]:
    pinned = {
        claim.identifier: {describe(item.target) for item in claim.edges if isinstance(item, Pins)}
        for claim in loaded.claims
    }
    claims = {claim.identifier: claim for claim in loaded.claims}
    pins = [
        Orphan(identifier, text)
        for identifier, versions in sorted(loaded.lock.entries.items())
        for text in sorted(versions)
        if text not in pinned.get(identifier, set[str]())
    ]
    reviews = [
        Orphan(identifier, f"reference {key}")
        for identifier, recorded in sorted(loaded.lock.reviews.items())
        for key in sorted(recorded)
        if unused_review(claims.get(identifier), key, bindings.get(identifier))
    ]
    return tuple(pins + reviews)


@dataclass(frozen=True, slots=True)
class Judgment:
    verdicts: tuple[Verdict, ...]
    mentions: tuple[MentionVerdict, ...]
    duplicates: tuple[DuplicateReference, ...]
    links: tuple[LinkFinding, ...]
    unreachable: tuple[Unreachable, ...]
    orphans: tuple[Orphan, ...]

    @property
    def ok(self) -> bool:
        return (
            all(verdict.state is State.VALID for verdict in self.verdicts)
            and all(item.state is State.VALID for item in self.mentions)
            and not self.duplicates
            and not self.links
            and not self.unreachable
        )


def judge(loaded: Loaded, universe: Universe) -> Judgment:
    """Judge claims, their references, implicit links, and host reachability in one universe."""
    resolver = Resolver(universe, {claim.identifier: claim.statement for claim in loaded.claims})
    bindings = bind(loaded)
    judged = verdicts(loaded, resolver, bindings)
    return Judgment(
        judged,
        mention_verdicts(loaded, bindings, judged),
        duplicate_references(loaded, universe, bindings),
        link_findings(resolver),
        unreachable_hosts(resolver, loaded.claims),
        orphans(loaded, bindings),
    )


# Navigation

LARGE_READ_BYTES = 1792
"""A larger `read` is complete but marked, so a caller can choose a subsection first."""


@dataclass(frozen=True, slots=True)
class SectionEntry:
    """One heading, its one-based inclusive lines with subsections, and the size of its `read`."""

    address: HeadingAnchor
    level: int
    start: int
    end: int
    size: int


@dataclass(frozen=True, slots=True)
class Outlined:
    path: RepoPath
    sections: tuple[SectionEntry, ...]


@dataclass(frozen=True, slots=True)
class SectionRead:
    entry: SectionEntry
    text: str
    subsections: tuple[HeadingAnchor, ...]
    """The direct subsections, which `text` leaves out."""


@dataclass(frozen=True, slots=True)
class Unaddressed:
    """The address of an `outline` or `read` names no readable section."""

    address: str
    cause: Invalid | Unresolved


def introduction(document: Page, heading: Heading) -> str:
    """The heading and its own text, up to the next heading of any level."""
    end = next(
        (later.line for later in document.headings if later.line > heading.line),
        len(document.lines),
    )
    return "".join(document.lines[heading.line : end]).rstrip()


def preamble(document: Page) -> str:
    """The text before the first heading, without frontmatter."""
    body = source_lines(without_frontmatter("".join(document.lines)))
    end = document.headings[0].line if document.headings else len(body)
    return "".join(body[:end]).strip()


def direct_subsections(document: Page, heading: Heading) -> Iterator[Heading]:
    """The subsections that no other subsection encloses. A skipped level does not hide one."""
    end = section_end(document, heading)
    highest = None
    for other in document.headings:
        if heading.line < other.line < end and (highest is None or other.level <= highest):
            highest = other.level
            yield other


def section_body(path: RepoPath, document: Page, heading: Heading) -> tuple[SectionEntry, str]:
    parents = lineage(document.headings, heading.line)
    parts = [preamble(document), *(introduction(document, parent) for parent in parents)]
    text = "\n\n".join(part for part in parts if part) + "\n"
    whole = "".join(document.lines[heading.line : section_end(document, heading)]).rstrip()
    entry = SectionEntry(
        HeadingAnchor(path, heading.slug),
        heading.level,
        heading.line + 1,
        heading.line + len(source_lines(whole)),
        len(text.encode()),
    )
    return entry, text


def navigated(tree: Tree, path: RepoPath) -> Page | Unresolved:
    if not markdown(path):
        return Unresolved(BrokenReason.UNSUPPORTED, f"{path} is not Markdown")
    text = tree_text(tree, path)
    return text if isinstance(text, Unresolved) else page(text)


def heading_at(document: Page, wanted: HeadingAnchor) -> Heading | Unresolved:
    for heading in document.headings:
        if heading.slug == wanted.slug:
            return heading
    return Unresolved(BrokenReason.MISSING, f"{wanted.path} has no section #{wanted.slug}")


def outline(tree: Tree, wanted: FileAnchor | HeadingAnchor) -> Outlined | Unresolved:
    document = navigated(tree, wanted.path)
    if isinstance(document, Unresolved):
        return document
    match wanted:
        case FileAnchor():
            chosen = document.headings
        case HeadingAnchor():
            top = heading_at(document, wanted)
            if isinstance(top, Unresolved):
                return top
            end = section_end(document, top)
            chosen = tuple(item for item in document.headings if top.line <= item.line < end)
    return Outlined(
        wanted.path, tuple(section_body(wanted.path, document, item)[0] for item in chosen)
    )


def read(tree: Tree, wanted: HeadingAnchor) -> SectionRead | Unresolved:
    document = navigated(tree, wanted.path)
    if isinstance(document, Unresolved):
        return document
    found = heading_at(document, wanted)
    if isinstance(found, Unresolved):
        return found
    entry, text = section_body(wanted.path, document, found)
    below = direct_subsections(document, found)
    return SectionRead(entry, text, tuple(HeadingAnchor(wanted.path, item.slug) for item in below))


def section_address(spec: str) -> HeadingAnchor | Invalid:
    parsed = slugged(spec.removeprefix("./"))
    return parsed if isinstance(parsed, Invalid) else HeadingAnchor(*parsed)


def page_address(spec: str) -> FileAnchor | HeadingAnchor | Invalid:
    if "#" in spec:
        return section_address(spec)
    path = repo_path(spec.removeprefix("./"))
    return path if isinstance(path, Invalid) else FileAnchor(path)


# Commands


@dataclass(frozen=True, slots=True)
class Check:
    pass


@dataclass(frozen=True, slots=True)
class Confirm:
    claims: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ConfirmMentions:
    """Re-record only these claims' mentions on one page, after re-reading them."""

    path: str
    claims: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Links:
    """Probe external links over the network; `check` stays offline."""


@dataclass(frozen=True, slots=True)
class Retract:
    claims: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Impact:
    paths: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Why:
    claim: str


type LedgerCommand = Check | Confirm | ConfirmMentions | Retract | Impact | Why


@dataclass(frozen=True, slots=True)
class Outline:
    address: str


@dataclass(frozen=True, slots=True)
class Read:
    address: str


type Navigation = Outline | Read
type Command = LedgerCommand | Links | Navigation


@dataclass(frozen=True, slots=True)
class Checked:
    judgment: Judgment


@dataclass(frozen=True, slots=True)
class Confirmed:
    claims: tuple[ClaimId, ...]


@dataclass(frozen=True, slots=True)
class ConfirmRefused:
    refusals: tuple[Verdict, ...]


@dataclass(frozen=True, slots=True)
class Retracted:
    claims: tuple[Claim, ...]
    references: tuple[Reference, ...]
    """References to the retracted claims; delete them in the same change."""


@dataclass(frozen=True, slots=True)
class RetractRefusal:
    claim: ClaimId
    dependents: tuple[ClaimId, ...]


@dataclass(frozen=True, slots=True)
class RetractRefused:
    refusals: tuple[RetractRefusal, ...]


@dataclass(frozen=True, slots=True)
class Hit:
    claim: ClaimId
    relation: str
    target: str


@dataclass(frozen=True, slots=True)
class Impacted:
    hits: tuple[Hit, ...]
    dependents: tuple[ClaimId, ...]


@dataclass(frozen=True, slots=True)
class Root:
    verdict: Verdict
    path: tuple[ClaimId, ...]


@dataclass(frozen=True, slots=True)
class Explained:
    verdict: Verdict
    closure: tuple[Verdict, ...]
    roots: tuple[Root, ...]


type Outcome = (
    Checked
    | LinkReport
    | Confirmed
    | ConfirmRefused
    | Retracted
    | RetractRefused
    | Impacted
    | Explained
    | Outlined
    | SectionRead
    | Unaddressed
    | InputErrors
    | Unavailable
)


def named(loaded: Loaded, names: Sequence[str]) -> tuple[ClaimId, ...] | InputErrors:
    known = {claim.identifier for claim in loaded.claims}
    unknown = [name for name in names if name not in known]
    if unknown:
        return InputErrors(tuple(UnknownClaim(ClaimId(name), CommandLine()) for name in unknown))
    return tuple(ClaimId(name) for name in dict.fromkeys(names))


def write_atomic(path: Path, text: str) -> None:
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".knowledge-") as stage:
        temporary = Path(stage, path.name)
        _ = temporary.write_text(text, encoding="utf-8", newline="\n")
        if path.is_file():
            temporary.chmod(path.stat().st_mode & 0o777)
        _ = temporary.replace(path)


def kept_reviews(
    loaded: Loaded, bindings: Mapping[ClaimId, Bindings], claim: Claim
) -> dict[str, Review]:
    return {
        key: item
        for key, item in loaded.lock.reviews.get(claim.identifier, {}).items()
        if not unused_review(claim, key, bindings[claim.identifier])
    }


def confirm(root: Path, loaded: Loaded, universe: Universe, names: tuple[ClaimId, ...]) -> Outcome:
    """Record current evidence versions and passage reviews for these claims; keep the rest."""
    judged = {verdict.claim.identifier: verdict for verdict in judge(loaded, universe).verdicts}
    refused = tuple(
        judged[name] for name in names if isinstance(judged[name].attestation, Unattestable)
    )
    if refused:
        return ConfirmRefused(refused)
    bindings = bind(loaded)
    entries: dict[ClaimId, Mapping[str, Version]] = {}
    reviews: dict[ClaimId, Mapping[str, Review]] = {}
    for claim in loaded.claims:
        pinned = {describe(item.target) for item in claim.edges if isinstance(item, Pins)}
        attestation = judged[claim.identifier].attestation
        if claim.identifier in names and isinstance(attestation, Attestable):
            current: Mapping[str, Version] = attestation.versions
            reviews[claim.identifier] = attestation.reviews
        else:
            current = loaded.lock.entries.get(claim.identifier, {})
            reviews[claim.identifier] = kept_reviews(loaded, bindings, claim)
        kept = {text: item for text, item in current.items() if text in pinned}
        if kept:
            entries[claim.identifier] = kept
    write_atomic(root / LOCK_NAME, serialize_lock(Lock(entries, reviews)))
    return Confirmed(names)


def confirm_mentions(
    root: Path, loaded: Loaded, universe: Universe, path: str, names: tuple[ClaimId, ...]
) -> Outcome:
    """Re-record these claims' mentions on one page and leave their evidence versions alone."""
    claims = {claim.identifier: claim for claim in loaded.claims}
    bindings = bind(loaded)
    judgment = judge(loaded, universe)
    reviews: dict[ClaimId, Mapping[str, Review]] = {
        claim.identifier: kept_reviews(loaded, bindings, claim) for claim in loaded.claims
    }
    missing: list[InputError] = []
    for name in names:
        on_page = [
            item
            for item in judgment.mentions
            if item.claim == name and binding_path(item.binding) == path
        ]
        if not on_page:
            missing.append(NoMention(name, path))
            continue
        others = {
            key: item
            for key, item in reviews[name].items()
            if binding_path(key) != path or key == host_text(claims[name].host)
        }
        fresh = {item.binding: item.review for item in on_page if item.review is not None}
        reviews[name] = {**others, **fresh}
    if missing:
        return InputErrors(tuple(missing))
    write_atomic(root / LOCK_NAME, serialize_lock(Lock(loaded.lock.entries, reviews)))
    return Confirmed(names)


def referrers(loaded: Loaded) -> dict[ClaimId, set[ClaimId]]:
    result: dict[ClaimId, set[ClaimId]] = {}
    for claim in loaded.claims:
        for identifier, _ in claim_targets(claim):
            result.setdefault(identifier, set[ClaimId]()).add(claim.identifier)
    return result


def without_blocks(text: str, blocks: Sequence[Claim]) -> str:
    lines = source_lines(text)
    for block in sorted(blocks, key=lambda claim: claim.location.line, reverse=True):
        end = block.end_line
        if PurePosixPath(block.location.path).name == LEDGER_NAME:
            while end < len(lines) and not lines[end].strip():
                end += 1
        del lines[block.location.line - 1 : end]
    return "".join(lines)


def retract(root: Path, loaded: Loaded, names: tuple[ClaimId, ...]) -> Outcome:
    users = referrers(loaded)
    refusals = tuple(
        RetractRefusal(name, tuple(sorted(users.get(name, set[ClaimId]()) - set(names))))
        for name in names
        if users.get(name, set[ClaimId]()) - set(names)
    )
    if refusals:
        return RetractRefused(refusals)
    chosen = tuple(claim for claim in loaded.claims if claim.identifier in names)
    by_ledger: dict[RepoPath, list[Claim]] = {}
    for claim in chosen:
        by_ledger.setdefault(claim.location.path, []).append(claim)
    for ledger, blocks in sorted(by_ledger.items()):
        target_path = root / ledger
        write_atomic(target_path, without_blocks(target_path.read_bytes().decode("utf-8"), blocks))
    cited = tuple(reference for reference in loaded.references if reference.claim in names)
    return Retracted(chosen, cited)


def overlaps(path: str, wanted: str) -> bool:
    return path == wanted or path.startswith(wanted + "/") or wanted.startswith(path + "/")


def target_paths(universe: Universe, wanted: Target) -> tuple[str, ...]:
    match wanted:
        case (
            FileAnchor(path)
            | LinesAnchor(path)
            | KeyAnchor(path)
            | KeysAnchor(path)
            | HeadingAnchor(path)
            | SymbolAnchor(path)
        ):
            return (path,)
        case SkillAnchor(plugin_name, skill_name):
            return tuple(
                path
                for candidate in universe.plugins.plugins
                if candidate.name == plugin_name
                for path in (
                    candidate.manifest,
                    *(skill.directory for skill in candidate.skills if skill.name == skill_name),
                )
            )
        case ClaimRef():
            return ()


def impact(loaded: Loaded, universe: Universe, paths: Sequence[str]) -> Impacted:
    wanted = [posixpath.normpath(path).strip("/") for path in paths]
    hits: list[Hit] = []
    for claim in loaded.claims:
        if any(overlaps(claim.host.path, item) for item in wanted):
            hits.append(Hit(claim.identifier, "in", host_text(claim.host)))
        for item in claim.edges:
            match item:
                case Pins(anchor_target) | Requires(anchor_target):
                    relation = Relation.PINS if isinstance(item, Pins) else Relation.REQUIRES
                    if any(
                        overlaps(path, each)
                        for path in target_paths(universe, anchor_target)
                        for each in wanted
                    ):
                        hits.append(Hit(claim.identifier, relation.value, describe(anchor_target)))
                case DependsOn():
                    continue
    hits.extend(
        dict.fromkeys(
            Hit(reference.claim, "references", reference.binding)
            for reference in loaded.references
            if any(overlaps(reference.source, item) for item in wanted)
        )
    )
    users = referrers(loaded)
    direct = {hit.claim for hit in hits}
    closure: set[ClaimId] = set()
    pending = list(direct)
    while pending:
        for user in users.get(pending.pop(), set[ClaimId]()):
            if user not in closure:
                closure.add(user)
                pending.append(user)
    return Impacted(tuple(hits), tuple(sorted(closure - direct)))


def explain(loaded: Loaded, universe: Universe, name: ClaimId) -> Explained:
    judged = {verdict.claim.identifier: verdict for verdict in judge(loaded, universe).verdicts}
    trail: dict[ClaimId, tuple[ClaimId, ...]] = {name: (name,)}
    pending = [name]
    while pending:
        current = pending.pop(0)
        for dependency in dependencies(judged[current].claim):
            if dependency not in trail:
                trail[dependency] = (*trail[current], dependency)
                pending.append(dependency)
    roots = tuple(
        Root(judged[identifier], path)
        for identifier, path in sorted(trail.items())
        if judged[identifier].state not in {State.VALID, State.SUSPECT}
    )
    return Explained(judged[name], tuple(judged[identifier] for identifier in sorted(trail)), roots)


def navigate(tree: Tree, command: Navigation) -> Outcome:
    match command:
        case Outline(spec):
            place = page_address(spec)
            found = place if isinstance(place, Invalid) else outline(tree, place)
        case Read(spec):
            place = section_address(spec)
            found = place if isinstance(place, Invalid) else read(tree, place)
    return Unaddressed(spec, found) if isinstance(found, Invalid | Unresolved) else found


def execute(root: Path, command: Command) -> Outcome:
    match command:
        case Outline() | Read():
            tree = working_tree(root)
            return tree if isinstance(tree, Unavailable) else navigate(tree, command)
        case Links() | Check() | Confirm() | ConfirmMentions() | Retract() | Impact() | Why():
            return execute_in_universe(root, command)


def execute_in_universe(root: Path, command: LedgerCommand | Links) -> Outcome:
    universe = default_universe(root)
    if isinstance(universe, Unavailable):
        return universe
    match command:
        case Links():
            # Liveness does not depend on the ledgers, so ledger input errors do not block it.
            return liveness(external_links(universe.tree))
        case Check() | Confirm() | ConfirmMentions() | Retract() | Impact() | Why():
            loaded = load(universe)
            if isinstance(loaded, InputErrors):
                return loaded
            return run_ledger(root, loaded, universe, command)


def run_ledger(root: Path, loaded: Loaded, universe: Universe, command: LedgerCommand) -> Outcome:
    match command:
        case Check():
            return Checked(judge(loaded, universe))
        case Confirm(names):
            chosen = named(loaded, names)
            return (
                chosen
                if isinstance(chosen, InputErrors)
                else confirm(root, loaded, universe, chosen)
            )
        case ConfirmMentions(path, names):
            chosen = named(loaded, names)
            page_path = posixpath.normpath(path).strip("/")
            return (
                chosen
                if isinstance(chosen, InputErrors)
                else confirm_mentions(root, loaded, universe, page_path, chosen)
            )
        case Retract(names):
            chosen = named(loaded, names)
            return chosen if isinstance(chosen, InputErrors) else retract(root, loaded, chosen)
        case Impact(paths):
            return impact(loaded, universe, paths)
        case Why(name):
            chosen = named(loaded, [name])
            return (
                chosen if isinstance(chosen, InputErrors) else explain(loaded, universe, chosen[0])
            )


# Projection: what a documentation site renders for a claim reference


@dataclass(frozen=True, slots=True)
class SourceRevision:
    """A repository browser base, such as `https://github.com/OWNER/REPO`, at one revision."""

    repository: str
    revision: str

    def url(self, path: str, fragment: str = "") -> str:
        base = f"{self.repository.rstrip('/')}/blob/{quote(self.revision)}/{quote(path)}"
        return f"{base}#{fragment}" if fragment else base


@dataclass(frozen=True, slots=True)
class EvidenceUrl:
    relation: Relation
    anchor: str
    url: str | None
    """None only for a `skill` anchor that no plugin in the universe lists."""


@dataclass(frozen=True, slots=True)
class ClaimProjection:
    claim: ClaimId
    statement: str
    state: State
    host: str
    evidence: tuple[EvidenceUrl, ...]


def skill_file(universe: Universe, wanted: SkillAnchor) -> str | None:
    return next(
        (
            f"{skill.directory}/SKILL.md"
            for candidate in universe.plugins.plugins
            if candidate.name == wanted.plugin
            for skill in candidate.skills
            if skill.name == wanted.name
        ),
        None,
    )


def evidence_anchors(claim: Claim) -> Iterator[tuple[Relation, Anchor]]:
    """The claim's `pins` and `requires` anchors in ledger order; claim targets are not evidence."""
    for item in claim.edges:
        match item:
            case Pins(wanted) | Requires(wanted):
                relation = Relation.PINS if isinstance(item, Pins) else Relation.REQUIRES
                match wanted:
                    case ClaimRef():
                        continue
                    case (
                        FileAnchor()
                        | LinesAnchor()
                        | KeyAnchor()
                        | KeysAnchor()
                        | HeadingAnchor()
                        | SymbolAnchor()
                        | SkillAnchor()
                    ):
                        yield relation, wanted
            case DependsOn():
                continue


def evidence_url(
    wanted: Anchor, verdict: Verdict, universe: Universe, site: SourceRevision
) -> str | None:
    match wanted:
        case FileAnchor(path) | KeyAnchor(path) | KeysAnchor(path) | SymbolAnchor(path):
            return site.url(path)
        case LinesAnchor(path, start, end):
            moved = next(
                (item for item in verdict.relocations if item.target == describe(wanted)), None
            )
            first, last = (start, end) if moved is None else (moved.start, moved.end)
            return site.url(path, f"L{first}-L{last}")
        case HeadingAnchor(path, slug):
            return site.url(path, slug)
        case SkillAnchor():
            found = skill_file(universe, wanted)
            return None if found is None else site.url(found)


def project(
    judgment: Judgment, universe: Universe, site: SourceRevision
) -> Mapping[ClaimId, ClaimProjection]:
    """Each claim's statement, state, and evidence URLs, from one `load` and `judge`.

    A site projector renders a claim reference from this value instead of reading ledgers.
    `lines` URLs follow the relocated span that `judge` observed.
    """
    projected: dict[ClaimId, ClaimProjection] = {}
    for verdict in judgment.verdicts:
        claim = verdict.claim
        evidence = tuple(
            EvidenceUrl(relation, describe(wanted), evidence_url(wanted, verdict, universe, site))
            for relation, wanted in evidence_anchors(claim)
        )
        projected[claim.identifier] = ClaimProjection(
            claim.identifier, claim.statement, verdict.state, host_text(claim.host), evidence
        )
    return projected


# External link liveness: the only network operation


class Liveness(StrEnum):
    LIVE = "LIVE"
    MOVED = "MOVED"
    """A permanent redirect reaches a live page; update the link to the target."""
    DEAD = "DEAD"
    """404 or 410."""
    RESTRICTED = "RESTRICTED"
    """401, 403, 429, or another client refusal: unknown, not dead."""
    UNREACHABLE = "UNREACHABLE"
    """DNS, TLS, connection, timeout, or 5xx."""


USER_AGENT = "Mozilla/5.0 (compatible; link-liveness-check/1.0)"
TIMEOUT_SECONDS = 10.0
WORKERS = 8
RETRY_DELAY_SECONDS = 2.0
MAX_REDIRECTS = 10
PERMANENT = frozenset({301, 308})


@dataclass(frozen=True, slots=True)
class ExternalLink:
    url: str
    sources: tuple[Location, ...]


@dataclass(frozen=True, slots=True)
class Probe:
    outcome: Liveness
    status: int | None
    target: str | None
    """The live destination of a MOVED link."""
    detail: str


@dataclass(frozen=True, slots=True)
class LinkLiveness:
    link: ExternalLink
    probe: Probe
    attempts: int


@dataclass(frozen=True, slots=True)
class LinkReport:
    results: tuple[LinkLiveness, ...]

    @property
    def ok(self) -> bool:
        return not any(
            item.probe.outcome in {Liveness.DEAD, Liveness.UNREACHABLE} for item in self.results
        )


def external_links(tree: Tree) -> tuple[ExternalLink, ...]:
    """Every http(s) link in authored Markdown, de-duplicated without its fragment."""
    found: dict[str, list[Location]] = {}
    for source, document in authored_markdown(tree):
        for link in document.links:
            parts = urlsplit(link.target)
            if parts.scheme not in {"http", "https"} or not parts.netloc:
                continue
            url = urlunsplit(parts._replace(fragment=""))
            found.setdefault(url, []).append(Location(source, link.line))
    return tuple(ExternalLink(url, tuple(found[url])) for url in sorted(found))


class _Unfollowed(urllib.request.HTTPRedirectHandler):
    """Report each redirect so a permanent one is distinguishable from a temporary one."""

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: object,
        code: int,
        msg: str,
        headers: object,
        newurl: str,
    ) -> urllib.request.Request | None:
        del req, fp, code, msg, headers, newurl
        return None


OPENER: urllib.request.OpenerDirector = urllib.request.build_opener(_Unfollowed())


@dataclass(frozen=True, slots=True)
class Answer:
    status: int
    location: str | None


@dataclass(frozen=True, slots=True)
class NoAnswer:
    detail: str


def request(url: str, method: str, timeout: float) -> Answer | NoAnswer:
    if urlsplit(url).scheme not in {"http", "https"}:
        return NoAnswer(f"only http(s) links are probed: {url}")
    headers = {"User-Agent": USER_AGENT}
    wanted = urllib.request.Request(url, method=method, headers=headers)  # noqa: S310 -- http(s) only, checked above
    try:
        with OPENER.open(wanted, timeout=timeout) as response:
            return Answer(int(response.status), None)
    except urllib.error.HTTPError as error:
        location = error.headers.get("Location")
        error.close()
        return Answer(error.code, location)
    except (OSError, http.client.HTTPException, ValueError) as error:
        # URLError (DNS, refusal, TLS) and timeouts are OSErrors.
        return NoAnswer(f"{type(error).__name__}: {error}")


def fetch(url: str, timeout: float) -> Answer | NoAnswer:
    """HEAD first; some servers refuse or mishandle HEAD, so a 4xx or 5xx retries as GET."""
    answer = request(url, "HEAD", timeout)
    match answer:
        case Answer(status) if status >= 400:  # noqa: PLR2004 -- HTTP error class
            return request(url, "GET", timeout)
        case Answer() | NoAnswer():
            return answer


def classify(status: int) -> Liveness:
    if 200 <= status < 300:  # noqa: PLR2004 -- HTTP success class
        return Liveness.LIVE
    if status in {404, 410}:
        return Liveness.DEAD
    if 400 <= status < 500:  # noqa: PLR2004 -- HTTP client-error class
        return Liveness.RESTRICTED
    return Liveness.UNREACHABLE


def probe(url: str, timeout: float = TIMEOUT_SECONDS) -> Probe:
    current = url
    permanent = False
    for _ in range(MAX_REDIRECTS + 1):
        match fetch(current, timeout):
            case NoAnswer(detail):
                return Probe(Liveness.UNREACHABLE, None, None, detail)
            case Answer(status, location) if 300 <= status < 400 and location:  # noqa: PLR2004
                permanent = permanent or status in PERMANENT
                current = urljoin(current, location)
            case Answer(status):
                outcome = classify(status)
                if outcome is Liveness.LIVE and permanent:
                    return Probe(Liveness.MOVED, status, current, f"moved to {current}")
                return Probe(outcome, status, None, f"HTTP {status}")
    return Probe(Liveness.UNREACHABLE, None, None, f"more than {MAX_REDIRECTS} redirects")


def liveness(
    links: Sequence[ExternalLink],
    timeout: float = TIMEOUT_SECONDS,
    retry_delay: float = RETRY_DELAY_SECONDS,
) -> LinkReport:
    """Probe each link with bounded concurrency; retry each UNREACHABLE result once."""

    def attempt(link: ExternalLink) -> Probe:
        return probe(link.url, timeout)

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        first = list(pool.map(attempt, links))
        again = [index for index, item in enumerate(first) if item.outcome is Liveness.UNREACHABLE]
        if again:
            clock.sleep(retry_delay)
        retried = pool.map(attempt, [links[index] for index in again])
        second = dict(zip(again, retried, strict=True))
    return LinkReport(
        tuple(
            LinkLiveness(link, second.get(index, first[index]), 2 if index in second else 1)
            for index, link in enumerate(links)
        )
    )


# Output


def location_document(location: Location) -> dict[str, object]:
    return {"path": location.path, "line": location.line}


def referrer_document(referrer: Location | CommandLine) -> dict[str, object]:
    match referrer:
        case Location():
            return location_document(referrer)
        case CommandLine():
            return {"path": None, "line": None}


def error_document(error: InputError) -> dict[str, object]:  # noqa: PLR0911 -- one return per closed error
    match error:
        case SyntaxFault(location, detail):
            return {"kind": "SYNTAX", **location_document(location), "detail": detail}
        case DuplicateId(claim, locations):
            return {
                "kind": "DUPLICATE_ID",
                "id": claim,
                "locations": [location_document(item) for item in locations],
            }
        case UnknownClaim(claim, referrer):
            return {"kind": "UNKNOWN_CLAIM", "id": claim, **referrer_document(referrer)}
        case DependencyCycle(claims):
            return {"kind": "CYCLE", "ids": list(claims)}
        case UnknownAnchorKind(location, kind):
            return {
                "kind": "UNKNOWN_ANCHOR_KIND",
                "anchorKind": kind,
                **location_document(location),
            }
        case UnknownSidecar(location, target):
            return {"kind": "UNKNOWN_SIDECAR", "target": target, **location_document(location)}
        case NoMention(claim, path):
            return {"kind": "NO_MENTION", "id": claim, "path": path}


def cause_document(cause: Cause) -> dict[str, object]:
    match cause:
        case Detached(reason):
            return {"state": State.DETACHED.value, "reason": reason.value}
        case Broken(relation, text, reason, detail):
            return {
                "state": State.BROKEN.value,
                "relation": relation.value,
                "target": text,
                "reason": reason.value,
                "detail": detail,
            }
        case Stale(text, reason):
            return {"state": State.STALE.value, "target": text, "reason": reason.value}
        case StalePassage(binding, reason):
            return {"state": State.STALE.value, "binding": binding, "reason": reason.value}
        case Suspect(dependency, dependency_state):
            return {
                "state": State.SUSPECT.value,
                "dependency": dependency,
                "dependencyState": dependency_state.value,
            }


def verdict_document(verdict: Verdict) -> dict[str, object]:
    return {
        "state": verdict.state.value,
        "host": host_text(verdict.claim.host),
        "causes": [cause_document(cause) for cause in verdict.causes],
        "relocations": [
            {"target": item.target, "start": item.start, "end": item.end}
            for item in verdict.relocations
        ],
    }


def judgment_document(judgment: Judgment) -> dict[str, object]:
    return {
        "type": "CHECKED",
        "ok": judgment.ok,
        "claims": {
            verdict.claim.identifier: verdict_document(verdict) for verdict in judgment.verdicts
        },
        "links": [
            {
                "kind": item.kind.value,
                "source": item.source,
                "line": item.line,
                "target": item.target,
            }
            for item in judgment.links
        ],
        "unreachable": [
            {"host": item.host, "claims": list(item.claims)} for item in judgment.unreachable
        ],
        "orphans": [{"claim": item.claim, "target": item.target} for item in judgment.orphans],
        "mentions": [
            {
                "claim": item.claim,
                "binding": item.binding,
                "state": item.state.value,
                "causes": [cause_document(cause) for cause in item.causes],
            }
            for item in judgment.mentions
        ],
        "duplicates": [
            {
                "kind": "DUPLICATE_REFERENCE",
                "claim": item.claim,
                "source": item.source,
                "line": item.line,
                "target": item.target,
            }
            for item in judgment.duplicates
        ],
    }


def link_report_document(report: LinkReport) -> dict[str, object]:
    counts = {outcome.value: 0 for outcome in Liveness}
    for item in report.results:
        counts[item.probe.outcome.value] += 1
    return {
        "type": "LINKS",
        "ok": report.ok,
        "counts": counts,
        "links": [
            {
                "url": item.link.url,
                "outcome": item.probe.outcome.value,
                "status": item.probe.status,
                "target": item.probe.target,
                "detail": item.probe.detail,
                "attempts": item.attempts,
                "sources": [location_document(source) for source in item.link.sources],
            }
            for item in report.results
        ],
    }


def cause_reason(cause: Invalid | Unresolved) -> str:
    match cause:
        case Invalid():
            return "INVALID"
        case Unresolved(reason):
            return reason.value


def entry_document(entry: SectionEntry) -> dict[str, object]:
    return {
        "address": f"{entry.address.path}#{entry.address.slug}",
        "level": entry.level,
        "start": entry.start,
        "end": entry.end,
        "bytes": entry.size,
        "large": entry.size > LARGE_READ_BYTES,
    }


def outcome_document(outcome: Outcome) -> dict[str, object]:  # noqa: C901, PLR0911, PLR0912 -- one return per closed outcome
    match outcome:
        case Checked(judgment):
            return judgment_document(judgment)
        case LinkReport():
            return link_report_document(outcome)
        case Confirmed(claims):
            return {"type": "CONFIRMED", "claims": list(claims)}
        case ConfirmRefused(refusals):
            return {
                "type": "REFUSED",
                "refusals": [
                    {"id": item.claim.identifier, **verdict_document(item)} for item in refusals
                ],
            }
        case Retracted(claims, references):
            return {
                "type": "RETRACTED",
                "claims": [
                    {
                        "id": claim.identifier,
                        "ledger": claim.location.path,
                        "host": host_text(claim.host),
                        "statement": claim.statement,
                        "references": [
                            {"path": item.source, "line": item.line}
                            for item in references
                            if item.claim == claim.identifier
                        ],
                    }
                    for claim in claims
                ],
            }
        case RetractRefused(refusals):
            return {
                "type": "REFUSED",
                "refusals": [
                    {"id": item.claim, "dependents": list(item.dependents)} for item in refusals
                ],
            }
        case Impacted(hits, dependents):
            return {
                "type": "IMPACT",
                "claims": [
                    {"id": hit.claim, "relation": hit.relation, "target": hit.target}
                    for hit in hits
                ],
                "dependents": list(dependents),
            }
        case Explained(verdict, closure, roots):
            return {
                "type": "WHY",
                "id": verdict.claim.identifier,
                "state": verdict.state.value,
                "closure": {
                    item.claim.identifier: {
                        "state": item.state.value,
                        "dependsOn": list(dependencies(item.claim)),
                    }
                    for item in closure
                },
                "roots": [
                    {
                        "id": root.verdict.claim.identifier,
                        "state": root.verdict.state.value,
                        "causes": [cause_document(cause) for cause in root.verdict.causes],
                        "path": list(root.path),
                    }
                    for root in roots
                ],
            }
        case Outlined(path, sections):
            return {
                "type": "OUTLINE",
                "path": path,
                "sections": [entry_document(entry) for entry in sections],
            }
        case SectionRead(entry, text, subsections):
            return {
                "type": "SECTION",
                **entry_document(entry),
                "subsections": [f"{item.path}#{item.slug}" for item in subsections],
                "text": text,
            }
        case Unaddressed(address, cause):
            return {
                "type": "UNADDRESSED",
                "address": address,
                "reason": cause_reason(cause),
                "detail": cause.detail,
            }
        case InputErrors(errors):
            return {"type": "INPUT_ERRORS", "errors": [error_document(error) for error in errors]}
        case Unavailable(detail):
            return {"type": "UNAVAILABLE", "detail": detail}


def exit_code(outcome: Outcome) -> int:
    match outcome:
        case Checked(judgment):
            return 0 if judgment.ok else 1
        case LinkReport():
            return 0 if outcome.ok else 1
        case Confirmed() | Retracted() | Impacted() | Explained() | Outlined() | SectionRead():
            return 0
        case ConfirmRefused() | RetractRefused():
            return 1
        case Unaddressed() | InputErrors() | Unavailable():
            return 2


def passage_reason_text(reason: PassageReason) -> str:
    match reason:
        case PassageReason.PASSAGE_CHANGED:
            return "passage changed"
        case PassageReason.STATEMENT_CHANGED:
            return "statement changed"
        case PassageReason.UNREVIEWED:
            return "not yet reviewed"


def cause_text(cause: Cause) -> str:
    match cause:
        case Detached(reason):
            return f"host {reason.value}"
        case Broken(relation, text, reason, detail):
            return f"{relation.value} {text}: {reason.value} ({detail})"
        case Stale(text, reason):
            return f"pins {text}: {reason.value}"
        case StalePassage(binding, reason):
            return f"reference {binding}: {passage_reason_text(reason)}"
        case Suspect(dependency, dependency_state):
            return f"depends-on claim {dependency} ({dependency_state.value})"


def verdict_lines(verdict: Verdict) -> list[str]:
    head = f"{verdict.state.value:<9}{verdict.claim.identifier}  {host_text(verdict.claim.host)}"
    details = [f"  {cause_text(cause)}" for cause in verdict.causes]
    moved = [
        f"  relocated {item.target} to L{item.start}-L{item.end}" for item in verdict.relocations
    ]
    return [head, *details, *moved]


def mention_lines(item: MentionVerdict) -> list[str]:
    head = f"{item.state.value:<9}{item.claim}  mentioned in {item.binding}"
    return [head, *(f"  {cause_text(cause)}" for cause in item.causes)]


def judgment_text(judgment: Judgment) -> list[str]:
    lines = [line for verdict in judgment.verdicts for line in verdict_lines(verdict)]
    lines.extend(line for item in judgment.mentions for line in mention_lines(item))
    lines.extend(
        f"DUPLICATE_REFERENCE {item.claim}  {item.source}:{item.line}  {item.target} "
        "repeats the claim's evidence; keep only the claim reference"
        for item in judgment.duplicates
    )
    lines.extend(
        f"LINK     {item.source}:{item.line}  {item.kind.value} {item.target}"
        for item in judgment.links
    )
    lines.extend(
        f"UNREACHABLE {item.host}  hosts {', '.join(item.claims)}; link it from {ROOT_HOST}"
        for item in judgment.unreachable
    )
    lines.extend(
        f"ORPHAN   {item.claim}  {item.target} (the next confirm prunes it)"
        for item in judgment.orphans
    )
    invalid = sum(verdict.state is not State.VALID for verdict in judgment.verdicts)
    unfit = sum(item.state is not State.VALID for item in judgment.mentions)
    lines.append(
        f"check: {len(judgment.verdicts)} claims, {invalid} not valid, "
        f"{len(judgment.mentions)} mentions, {unfit} not valid, "
        f"{len(judgment.duplicates)} duplicate references, "
        f"{len(judgment.links)} link findings, {len(judgment.unreachable)} unreachable hosts"
    )
    return lines


def link_report_text(report: LinkReport) -> list[str]:
    lines = [
        f"{item.probe.outcome.value:<12}{item.link.url}"
        + ("" if item.probe.target is None else f" -> {item.probe.target}")
        + f"  {item.probe.detail}; attempts {item.attempts}; "
        + f"first at {item.link.sources[0].path}:{item.link.sources[0].line}"
        for item in report.results
        if item.probe.outcome is not Liveness.LIVE
    ]
    counts = dict.fromkeys(Liveness, 0)
    for item in report.results:
        counts[item.probe.outcome] += 1
    summary = ", ".join(f"{count} {outcome.value}" for outcome, count in counts.items())
    lines.append(f"links: {len(report.results)} external, {summary}")
    return lines


def entry_text(entry: SectionEntry) -> str:
    mark = "  large" if entry.size > LARGE_READ_BYTES else ""
    address = f"{entry.address.path}#{entry.address.slug}"
    return f"{address}  L{entry.start}-L{entry.end}  {entry.size} bytes{mark}"


def section_text(found: SectionRead) -> list[str]:
    """One header, the omitted subsections, and a blank line before the section itself."""
    lines = [entry_text(found.entry)]
    if found.subsections:
        omitted = " ".join(f"#{item.slug}" for item in found.subsections)
        lines.append(f"subsections not shown: {omitted}")
    return [*lines, "", found.text.removesuffix("\n")]


def outcome_text(outcome: Outcome) -> str:  # noqa: C901, PLR0912 -- one branch per closed outcome
    match outcome:
        case Checked(judgment):
            lines = judgment_text(judgment)
        case LinkReport():
            lines = link_report_text(outcome)
        case Confirmed(claims):
            lines = [f"confirmed {', '.join(claims)} in {LOCK_NAME}"]
        case ConfirmRefused(refusals):
            lines = ["refused: re-anchor or edit these claims before confirming"]
            lines.extend(line for item in refusals for line in verdict_lines(item))
        case Retracted(claims, references):
            lines = [
                f"retracted {claim.identifier}; now remove from {host_text(claim.host)}: {claim.statement}"
                for claim in claims
            ]
            lines.extend(
                f"  and remove the reference to {item.claim} at {item.source}:{item.line}"
                for item in references
            )
        case RetractRefused(refusals):
            lines = [
                f"refused: {item.claim} is still used by {', '.join(item.dependents)}"
                for item in refusals
            ]
        case Impacted(hits, dependents):
            lines = [f"{hit.claim}  {hit.relation} {hit.target}" for hit in hits]
            lines.extend(f"{dependent}  dependent" for dependent in dependents)
        case Explained(verdict, _, roots):
            lines = verdict_lines(verdict)
            lines.extend(
                f"root {' -> '.join(root.path)}: {root.verdict.state.value}" for root in roots
            )
        case Outlined(path, sections):
            lines = [entry_text(entry) for entry in sections] or [f"{path} has no headings"]
        case SectionRead():
            lines = section_text(outcome)
        case Unaddressed(address, cause):
            lines = [f"{cause_reason(cause)} {address}: {cause.detail}"]
        case InputErrors(errors):
            lines = [json.dumps(error_document(error)) for error in errors]
        case Unavailable(detail):
            lines = [f"unavailable: {detail}"]
    return "\n".join(lines)


class CommandName(StrEnum):
    CHECK = "check"
    CONFIRM = "confirm"
    RETRACT = "retract"
    IMPACT = "impact"
    WHY = "why"
    LINKS = "links"
    OUTLINE = "outline"
    READ = "read"


HELP = {
    CommandName.CHECK: "Judge every claim, reference, link, and host offline; never writes",
    CommandName.CONFIRM: "Record current evidence versions and passage reviews for these claims",
    CommandName.RETRACT: "Remove these claims from their ledgers",
    CommandName.IMPACT: "List claims that pin, require, host, or reference these paths",
    CommandName.WHY: "Explain a claim's state through its dependency closure",
    CommandName.LINKS: "Probe external links in authored Markdown over the network",
    CommandName.OUTLINE: "List a Markdown page's sections with their lines and read sizes",
    CommandName.READ: "Print one section after the introductions of its parent sections",
}


def operands(name: CommandName, command: argparse.ArgumentParser) -> None:
    match name:
        case CommandName.CHECK:
            return
        case CommandName.CONFIRM:
            _ = command.add_argument(
                "--mention", metavar="PATH", help="Re-record only these claims' mentions on PATH"
            )
            _ = command.add_argument("ids", nargs="+", metavar="ID")
        case CommandName.RETRACT:
            _ = command.add_argument("ids", nargs="+", metavar="ID")
        case CommandName.IMPACT:
            _ = command.add_argument("paths", nargs="+", metavar="PATH")
        case CommandName.WHY:
            _ = command.add_argument("id", metavar="ID")
        case CommandName.LINKS:
            _ = command.add_argument(
                "--external",
                action="store_true",
                required=True,
                help="Check http(s) links; `check` judges internal links offline",
            )
        case CommandName.OUTLINE:
            _ = command.add_argument("address", metavar="PATH[#SLUG]")
        case CommandName.READ:
            _ = command.add_argument("address", metavar="PATH#SLUG")


def selected(name: CommandName, parsed: argparse.Namespace) -> Command:  # noqa: PLR0911 -- one return per closed command
    match name:
        case CommandName.CHECK:
            return Check()
        case CommandName.CONFIRM:
            ids = tuple(parsed.ids)
            page_path = parsed.mention
            return Confirm(ids) if page_path is None else ConfirmMentions(str(page_path), ids)
        case CommandName.RETRACT:
            return Retract(tuple(parsed.ids))
        case CommandName.IMPACT:
            return Impact(tuple(parsed.paths))
        case CommandName.WHY:
            return Why(str(parsed.id))
        case CommandName.LINKS:
            return Links()
        case CommandName.OUTLINE:
            return Outline(str(parsed.address))
        case CommandName.READ:
            return Read(str(parsed.address))


def arguments(argv: Sequence[str] | None) -> tuple[Path, Command, bool]:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Repository root")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in CommandName:
        command = commands.add_parser(name.value, help=HELP[name])
        _ = command.add_argument("--json", action="store_true", help="Print one JSON document")
        operands(name, command)
    parsed = parser.parse_args(argv)
    return (
        Path(parsed.repo).resolve(),
        selected(CommandName(parsed.command), parsed),
        bool(parsed.json),
    )


def main(argv: Sequence[str] | None = None) -> int:
    root, command, as_json = arguments(argv)
    try:
        outcome = execute(root, command)
    except OSError as error:
        outcome = Unavailable(f"cannot read or write a file: {error}")
    print(json.dumps(outcome_document(outcome)) if as_json else outcome_text(outcome))
    return exit_code(outcome)


if __name__ == "__main__":
    raise SystemExit(main())
