#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["pyyaml==6.0.3"]
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Find the mechanical contract weaknesses in one OpenAPI 3.0.x or 3.1.x document.

Print one JSON object. Exit 0 for CLEAN, 1 for FINDINGS, and 2 when the document
or the arguments give no complete evidence.

This is not an OpenAPI validator, and CLEAN is not a rating. It does not check:
- the document against the OpenAPI meta-schema, or keywords and fields it does not name;
- examples and defaults against their schemas (except `default: null`), or regular expressions;
- whether a constraint, null, status code, or `anyOf` overlap is right for the domain;
- array bounds, tags, descriptions, response headers, scopes, or missing security;
- a property that one `allOf` branch declares and another branch constrains;
- error responses of webhooks and callbacks, which the API client sends;
- links, remote references, a custom `jsonSchemaDialect`, generated clients, or the running service.
"""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import NewType, NoReturn, assert_never, override
from urllib.parse import unquote

import yaml

SCHEMA_VERSION = 1
MAXIMUM_NODES = 2_000_000
MINIMUM_FAMILY = 2
Pointer = NewType("Pointer", str)
ROOT = Pointer("#")
NO_NAMES: frozenset[str] = frozenset()


class Outcome(StrEnum):
    CLEAN = "CLEAN"
    FINDINGS = "FINDINGS"
    EMPTY_CONTRACT = "EMPTY_CONTRACT"
    UNRESOLVED_REFERENCES = "UNRESOLVED_REFERENCES"
    NOT_OPENAPI = "NOT_OPENAPI"
    UNSUPPORTED_VERSION = "UNSUPPORTED_VERSION"
    UNREADABLE_INPUT = "UNREADABLE_INPUT"
    MALFORMED_INPUT = "MALFORMED_INPUT"
    INVALID_ACCEPTANCE = "INVALID_ACCEPTANCE"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"


class Axis(StrEnum):
    OPERATION_COMPLETENESS = "OPERATION_COMPLETENESS"
    SCHEMA_INVARIANTS = "SCHEMA_INVARIANTS"
    VARIANT_MODELING = "VARIANT_MODELING"
    ERROR_AND_SECURITY = "ERROR_AND_SECURITY"


class Rule(StrEnum):
    OPERATION_ID_MISSING = "OPERATION_ID_MISSING"
    OPERATION_ID_DUPLICATE = "OPERATION_ID_DUPLICATE"
    PATH_PARAMETER_OPTIONAL = "PATH_PARAMETER_OPTIONAL"
    PARAMETER_WITHOUT_SCHEMA = "PARAMETER_WITHOUT_SCHEMA"
    JSON_BODY_WITHOUT_SCHEMA = "JSON_BODY_WITHOUT_SCHEMA"
    NO_CONTENT_WITH_BODY = "NO_CONTENT_WITH_BODY"
    OPEN_OBJECT = "OPEN_OBJECT"
    CATCH_ALL_SCHEMA = "CATCH_ALL_SCHEMA"
    UNCONSTRAINED_STRING = "UNCONSTRAINED_STRING"
    UNCONSTRAINED_NUMBER = "UNCONSTRAINED_NUMBER"
    UNCONSTRAINED_MAP_KEYS = "UNCONSTRAINED_MAP_KEYS"
    ARRAY_WITHOUT_ITEMS = "ARRAY_WITHOUT_ITEMS"
    NULL_ADMITTED = "NULL_ADMITTED"
    NULL_PROFILE_MISMATCH = "NULL_PROFILE_MISMATCH"
    CLOSED_BRANCH_CONFLICT = "CLOSED_BRANCH_CONFLICT"
    ONE_OF_WITHOUT_DISCRIMINATOR = "ONE_OF_WITHOUT_DISCRIMINATOR"
    DISCRIMINATOR_PROPERTY_MISSING = "DISCRIMINATOR_PROPERTY_MISSING"
    DISCRIMINATOR_PROPERTY_OPTIONAL = "DISCRIMINATOR_PROPERTY_OPTIONAL"
    DISCRIMINATOR_VALUE_OPEN = "DISCRIMINATOR_VALUE_OPEN"
    DISCRIMINATOR_VALUE_MISMATCH = "DISCRIMINATOR_VALUE_MISMATCH"
    DISCRIMINATOR_MAPPING_TARGET = "DISCRIMINATOR_MAPPING_TARGET"
    ERROR_RESPONSE_MISSING = "ERROR_RESPONSE_MISSING"
    ERROR_RESPONSE_WITHOUT_SCHEMA = "ERROR_RESPONSE_WITHOUT_SCHEMA"
    SECURITY_SCHEME_UNDEFINED = "SECURITY_SCHEME_UNDEFINED"


def axis_of(rule: Rule) -> Axis:
    match rule:
        case (
            Rule.OPERATION_ID_MISSING
            | Rule.OPERATION_ID_DUPLICATE
            | Rule.PATH_PARAMETER_OPTIONAL
            | Rule.PARAMETER_WITHOUT_SCHEMA
            | Rule.JSON_BODY_WITHOUT_SCHEMA
            | Rule.NO_CONTENT_WITH_BODY
        ):
            return Axis.OPERATION_COMPLETENESS
        case (
            Rule.OPEN_OBJECT
            | Rule.CATCH_ALL_SCHEMA
            | Rule.UNCONSTRAINED_STRING
            | Rule.UNCONSTRAINED_NUMBER
            | Rule.UNCONSTRAINED_MAP_KEYS
            | Rule.ARRAY_WITHOUT_ITEMS
            | Rule.NULL_ADMITTED
            | Rule.NULL_PROFILE_MISMATCH
        ):
            return Axis.SCHEMA_INVARIANTS
        case (
            Rule.CLOSED_BRANCH_CONFLICT
            | Rule.ONE_OF_WITHOUT_DISCRIMINATOR
            | Rule.DISCRIMINATOR_PROPERTY_MISSING
            | Rule.DISCRIMINATOR_PROPERTY_OPTIONAL
            | Rule.DISCRIMINATOR_VALUE_OPEN
            | Rule.DISCRIMINATOR_VALUE_MISMATCH
            | Rule.DISCRIMINATOR_MAPPING_TARGET
        ):
            return Axis.VARIANT_MODELING
        case (
            Rule.ERROR_RESPONSE_MISSING
            | Rule.ERROR_RESPONSE_WITHOUT_SCHEMA
            | Rule.SECURITY_SCHEME_UNDEFINED
        ):
            return Axis.ERROR_AND_SECURITY
        case _:
            assert_never(rule)


class UnresolvedReason(StrEnum):
    MISSING_TARGET = "MISSING_TARGET"
    REMOTE_DOCUMENT = "REMOTE_DOCUMENT"
    WRONG_KIND = "WRONG_KIND"
    CIRCULAR_ALIAS = "CIRCULAR_ALIAS"
    UNSUPPORTED_FORM = "UNSUPPORTED_FORM"


# --- Located YAML or JSON -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Problem:
    detail: str
    line: int | None = None


class RejectedError(Exception):
    """The input cannot support a lint verdict."""

    def __init__(self, outcome: Outcome, *problems: Problem) -> None:
        super().__init__(outcome.value)
        self.outcome: Outcome = outcome
        self.problems: tuple[Problem, ...] = problems


class ScalarKind(StrEnum):
    STRING = "STRING"
    NUMBER = "NUMBER"
    BOOLEAN = "BOOLEAN"
    NULL = "NULL"


@dataclass(frozen=True, slots=True)
class Scalar:
    kind: ScalarKind
    text: str
    line: int


@dataclass(frozen=True, slots=True)
class Items:
    values: tuple["Node", ...]
    line: int


@dataclass(frozen=True, slots=True)
class Fields:
    entries: dict[str, "Node"]
    line: int


type Node = Scalar | Items | Fields

SCALAR_KINDS = {
    "tag:yaml.org,2002:str": ScalarKind.STRING,
    # An unquoted date is a string in the JSON data model that OpenAPI uses.
    "tag:yaml.org,2002:timestamp": ScalarKind.STRING,
    "tag:yaml.org,2002:int": ScalarKind.NUMBER,
    "tag:yaml.org,2002:float": ScalarKind.NUMBER,
    "tag:yaml.org,2002:bool": ScalarKind.BOOLEAN,
    "tag:yaml.org,2002:null": ScalarKind.NULL,
}
MERGE_TAG = "tag:yaml.org,2002:merge"


def malformed(detail: str, line: int | None = None, cause: Exception | None = None) -> NoReturn:
    raise RejectedError(Outcome.MALFORMED_INPUT, Problem(detail, line)) from cause


@dataclass(slots=True)
class Reader:
    """Convert composed YAML nodes to located values. An entry has the line of its key."""

    open_nodes: set[int] = field(default_factory=set)
    count: int = 0

    def read(self, node: yaml.Node, line: int) -> Node:
        self.count += 1
        if id(node) in self.open_nodes:
            malformed("A YAML alias contains itself", line)
        if self.count > MAXIMUM_NODES:
            malformed(f"The document expands to more than {MAXIMUM_NODES} nodes", line)
        if isinstance(node, yaml.ScalarNode):
            kind = SCALAR_KINDS.get(node.tag)
            if kind is None:
                malformed(f"Unsupported YAML tag {node.tag}", line)
            return Scalar(kind, str(node.value), line)
        self.open_nodes.add(id(node))
        try:
            if isinstance(node, yaml.SequenceNode):
                return Items(
                    tuple(self.read(item, item.start_mark.line + 1) for item in node.value), line
                )
            if isinstance(node, yaml.MappingNode):
                return self.fields(node, line)
        finally:
            self.open_nodes.discard(id(node))
        malformed("Unsupported YAML node", line)

    def fields(self, node: yaml.MappingNode, line: int) -> Fields:
        entries: dict[str, Node] = {}
        merged: dict[str, Node] = {}
        for key, value in node.value:
            key_line = key.start_mark.line + 1
            if not isinstance(key, yaml.ScalarNode):
                malformed("A mapping key is not a scalar", key_line)
            if key.tag == MERGE_TAG:
                merged = self.merge(value, key_line) | merged
                continue
            name = str(key.value)
            if name in entries:
                malformed(f"Duplicate key {name!r}", key_line)
            entries[name] = self.read(value, key_line)
        return Fields(merged | entries, line)

    def merge(self, value: yaml.Node, line: int) -> dict[str, Node]:
        source = self.read(value, line)
        parts = source.values if isinstance(source, Items) else (source,)
        merged: dict[str, Node] = {}
        for part in parts:
            if not isinstance(part, Fields):
                malformed("A YAML merge key needs a mapping", line)
            merged = part.entries | merged
        return merged


def read_document(path: Path) -> Node | None:
    """Return None for an empty document."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as error:
        reason = error.strerror if isinstance(error, OSError) else "The file is not UTF-8"
        raise RejectedError(Outcome.UNREADABLE_INPUT, Problem(str(reason))) from error
    try:
        # YAML forbids the tabs that JSON permits between tokens. JSON strings hold no raw tab.
        _ = json.loads(text)
        text = text.replace("\t", " ")
    except (ValueError, RecursionError):
        pass
    try:
        composed = yaml.compose(text, Loader=yaml.SafeLoader)
        return None if composed is None else Reader().read(composed, composed.start_mark.line + 1)
    except yaml.MarkedYAMLError as error:
        mark = error.problem_mark
        malformed(str(error.problem), mark.line + 1 if mark else None, cause=error)
    except yaml.YAMLError as error:
        malformed(str(error), cause=error)
    except RecursionError as error:
        malformed("The document nests too deeply to read", cause=error)


def is_true(node: Node | None) -> bool:
    return (
        isinstance(node, Scalar)
        and node.kind is ScalarKind.BOOLEAN
        and node.text.lower() in {"true", "yes", "on"}
    )


def is_false(node: Node | None) -> bool:
    return isinstance(node, Scalar) and node.kind is ScalarKind.BOOLEAN and not is_true(node)


def is_null(node: Node | None) -> bool:
    return isinstance(node, Scalar) and node.kind is ScalarKind.NULL


def string(node: Node | None) -> str | None:
    return node.text if isinstance(node, Scalar) and node.kind is ScalarKind.STRING else None


def texts(node: Node | None) -> tuple[str, ...]:
    """Read one scalar or a list of scalars, such as `type` in either profile."""
    values = node.values if isinstance(node, Items) else (node,)
    return tuple(value.text for value in values if isinstance(value, Scalar))


def entries(node: Node | None) -> dict[str, Node]:
    return node.entries if isinstance(node, Fields) else {}


def child(pointer: Pointer, *tokens: str | int) -> Pointer:
    escaped = (str(token).replace("~", "~0").replace("/", "~1") for token in tokens)
    return Pointer("/".join((pointer, *escaped)))


def tokens_of(pointer: Pointer) -> list[str]:
    return [part.replace("~1", "/").replace("~0", "~") for part in pointer.split("/")[1:]]


def texts_of_values(node: Node | None) -> Iterator[str]:
    return (text for value in entries(node).values() for text in texts(value))


def is_remote(text: str) -> bool:
    """Tell a mapping value that names another document from a component name."""
    return not text.startswith("#") and ("/" in text or text.endswith((".yaml", ".yml", ".json")))


# --- OpenAPI positions ----------------------------------------------------------------


class Profile(StrEnum):
    V3_0 = "3.0"
    V3_1 = "3.1"


class Kind(StrEnum):
    ROOT = "ROOT"
    COMPONENTS = "COMPONENTS"
    PATH_ITEM = "PATH_ITEM"
    OPERATION = "OPERATION"
    PARAMETER = "PARAMETER"
    HEADER = "HEADER"
    REQUEST_BODY = "REQUEST_BODY"
    RESPONSE = "RESPONSE"
    MEDIA_TYPE = "MEDIA_TYPE"
    ENCODING = "ENCODING"
    CALLBACK = "CALLBACK"
    LINK = "LINK"
    EXAMPLE = "EXAMPLE"
    SECURITY_SCHEME = "SECURITY_SCHEME"
    SCHEMA = "SCHEMA"


class Shape(StrEnum):
    ONE = "ONE"
    LIST = "LIST"
    MAP = "MAP"
    EXTENSIBLE_MAP = "EXTENSIBLE_MAP"


@dataclass(frozen=True, slots=True)
class Slot:
    key: str
    shape: Shape
    kind: Kind


def slots(shape: Shape, kind: Kind, *keys: str) -> tuple[Slot, ...]:
    return tuple(Slot(key, shape, kind) for key in keys)


METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
CONTENT: tuple[Slot, ...] = slots(Shape.MAP, Kind.MEDIA_TYPE, "content")
EXAMPLES: tuple[Slot, ...] = slots(Shape.MAP, Kind.EXAMPLE, "examples")
HEADERS: tuple[Slot, ...] = slots(Shape.MAP, Kind.HEADER, "headers")
PARAMETERS: tuple[Slot, ...] = slots(Shape.LIST, Kind.PARAMETER, "parameters")
SCHEMA_VALUE: tuple[Slot, ...] = slots(Shape.ONE, Kind.SCHEMA, "schema")
SLOTS: dict[Kind, tuple[Slot, ...]] = {
    Kind.ROOT: (
        *slots(Shape.EXTENSIBLE_MAP, Kind.PATH_ITEM, "paths"),
        *slots(Shape.MAP, Kind.PATH_ITEM, "webhooks"),
        *slots(Shape.ONE, Kind.COMPONENTS, "components"),
    ),
    Kind.COMPONENTS: (
        *slots(Shape.MAP, Kind.SCHEMA, "schemas"),
        *slots(Shape.MAP, Kind.RESPONSE, "responses"),
        *slots(Shape.MAP, Kind.PARAMETER, "parameters"),
        *EXAMPLES,
        *slots(Shape.MAP, Kind.REQUEST_BODY, "requestBodies"),
        *HEADERS,
        *slots(Shape.MAP, Kind.SECURITY_SCHEME, "securitySchemes"),
        *slots(Shape.MAP, Kind.LINK, "links"),
        *slots(Shape.MAP, Kind.CALLBACK, "callbacks"),
        *slots(Shape.MAP, Kind.PATH_ITEM, "pathItems"),
    ),
    Kind.PATH_ITEM: (*slots(Shape.ONE, Kind.OPERATION, *METHODS), *PARAMETERS),
    Kind.OPERATION: (
        *PARAMETERS,
        *slots(Shape.ONE, Kind.REQUEST_BODY, "requestBody"),
        *slots(Shape.EXTENSIBLE_MAP, Kind.RESPONSE, "responses"),
        *slots(Shape.MAP, Kind.CALLBACK, "callbacks"),
    ),
    Kind.PARAMETER: (*SCHEMA_VALUE, *CONTENT, *EXAMPLES),
    Kind.HEADER: (*SCHEMA_VALUE, *CONTENT, *EXAMPLES),
    Kind.REQUEST_BODY: CONTENT,
    Kind.RESPONSE: (*HEADERS, *CONTENT, *slots(Shape.MAP, Kind.LINK, "links")),
    Kind.MEDIA_TYPE: (
        *SCHEMA_VALUE,
        *EXAMPLES,
        *slots(Shape.MAP, Kind.ENCODING, "encoding"),
    ),
    Kind.ENCODING: HEADERS,
    Kind.CALLBACK: (),
    Kind.LINK: (),
    Kind.EXAMPLE: (),
    Kind.SECURITY_SCHEME: (),
    Kind.SCHEMA: (
        *slots(Shape.LIST, Kind.SCHEMA, "allOf", "oneOf", "anyOf"),
        *slots(Shape.ONE, Kind.SCHEMA, "not", "items", "additionalProperties"),
        *slots(Shape.MAP, Kind.SCHEMA, "properties"),
    ),
}
SCHEMA_SLOTS_3_1 = (
    *slots(Shape.LIST, Kind.SCHEMA, "prefixItems"),
    *slots(Shape.ONE, Kind.SCHEMA, "if", "then", "else", "contains", "propertyNames"),
    *slots(Shape.ONE, Kind.SCHEMA, "unevaluatedItems", "unevaluatedProperties", "contentSchema"),
    *slots(Shape.MAP, Kind.SCHEMA, "patternProperties", "dependentSchemas"),
    # The 2020-12 meta-schema still gives `definitions` the meaning of `$defs`.
    *slots(Shape.MAP, Kind.SCHEMA, "$defs", "definitions"),
)
PREDICATES = frozenset({"not", "if", "contains"})
CHOICES = frozenset({"oneOf", "anyOf"})
BRANCHES = PREDICATES | {"allOf", "then", "else", "dependentSchemas"}
IN_PLACE = (BRANCHES | CHOICES) - {"contains"}
"""Keywords whose subschemas apply to the same value, so that a cycle of them never ends."""
REFERENCEABLE = frozenset(Kind) - {
    *(Kind.ROOT, Kind.COMPONENTS, Kind.OPERATION, Kind.MEDIA_TYPE, Kind.ENCODING),
}
EXTRAS = ("additionalProperties", "unevaluatedProperties")
TYPES = frozenset({"string", "number", "integer", "boolean", "object", "array", "null"})


@dataclass(frozen=True, slots=True)
class Site:
    pointer: Pointer
    kind: Kind
    node: Fields
    via: str
    """The keyword or map that holds this object."""
    holder: Pointer
    """The object that has this keyword or map."""
    predicate: bool
    """True inside `not`, `if`, or `contains`, which test a value and do not describe it."""

    def get(self, key: str) -> Node | None:
        return self.node.entries.get(key)


@dataclass(frozen=True, slots=True)
class Unresolved:
    reason: UnresolvedReason
    pointer: Pointer
    line: int
    reference: str


@dataclass(frozen=True, slots=True)
class Contract:
    profile: Profile
    version: str
    root: Fields
    sites: dict[Pointer, Site]
    references: dict[Pointer, Pointer]
    unresolved: tuple[Unresolved, ...]

    def of_kind(self, kind: Kind) -> Iterator[Site]:
        return (site for site in self.sites.values() if site.kind is kind)

    def resolve(self, pointer: Pointer) -> Site | None:
        """Follow references that replace the whole object. None names an unresolved one."""
        while "$ref" in self.sites[pointer].node.entries:
            target = self.references.get(pointer)
            if target is None:
                return None
            pointer = target
        return self.sites[pointer]


@dataclass(slots=True)
class Indexer:
    """Give each OpenAPI object its position, and reject shapes that would hide content."""

    root: Fields
    profile: Profile
    sites: dict[Pointer, Site] = field(default_factory=dict)
    references: dict[Pointer, Pointer] = field(default_factory=dict)
    unresolved: list[Unresolved] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    pending: list[Site] = field(default_factory=list)
    waiting: list[tuple[Site, str]] = field(default_factory=list)

    def index(self, version: str) -> Contract:
        self.pending.append(Site(ROOT, Kind.ROOT, self.root, "", ROOT, predicate=False))
        self.walk()
        # Only the walk assigns a kind, so a target must be an object that it found.
        for site, text in self.waiting:
            self.local_reference(site, text)
        self.drop_circular_references()
        if self.problems:
            raise RejectedError(
                Outcome.MALFORMED_INPUT, *sorted(self.problems, key=lambda item: item.line or 0)
            )
        return Contract(
            self.profile,
            version,
            self.root,
            self.sites,
            self.references,
            tuple(sorted(self.unresolved, key=lambda item: item.line)),
        )

    def walk(self) -> None:
        while self.pending:
            site = self.pending.pop()
            if site.pointer in self.sites:
                continue
            self.sites[site.pointer] = site
            replaced = "$ref" in site.node.entries and self.reference(site)
            if not replaced:
                self.descend(site)

    def descend(self, site: Site) -> None:
        if site.kind is Kind.CALLBACK:
            self.expand(site, Slot("", Shape.EXTENSIBLE_MAP, Kind.PATH_ITEM), site.node)
            return
        if site.kind is Kind.SCHEMA:
            self.check_schema(site)
        elif site.kind in {Kind.ROOT, Kind.OPERATION}:
            self.expect(site, "security", Items)
        known = SLOTS[site.kind]
        if site.kind is Kind.SCHEMA and self.profile is Profile.V3_1:
            known = (*known, *SCHEMA_SLOTS_3_1)
        for slot in known:
            value = site.get(slot.key)
            if value is not None:
                self.expand(site, slot, value)

    def expand(self, site: Site, slot: Slot, value: Node) -> None:
        pointer = child(site.pointer, slot.key) if slot.key else site.pointer
        match slot.shape:
            case Shape.ONE:
                self.place(site, slot, pointer, value)
            case Shape.LIST:
                if not isinstance(value, Items):
                    self.problem(pointer, "must be a list", value.line)
                    return
                for number, item in enumerate(value.values):
                    self.place(site, slot, child(pointer, number), item)
            case Shape.MAP | Shape.EXTENSIBLE_MAP:
                if not isinstance(value, Fields):
                    self.problem(pointer, "must be a mapping", value.line)
                    return
                extensible = slot.shape is Shape.EXTENSIBLE_MAP
                for name, item in value.entries.items():
                    if not (extensible and name.startswith("x-")):
                        self.place(site, slot, child(pointer, name), item)
            case _:
                assert_never(slot.shape)

    def place(self, parent: Site, slot: Slot, pointer: Pointer, value: Node) -> None:
        if slot.kind is Kind.SCHEMA and (is_true(value) or is_false(value)):
            if self.profile is Profile.V3_0 and slot.key != "additionalProperties":
                self.problem(pointer, "is a boolean schema, which OpenAPI 3.0 lacks", value.line)
            if self.profile is Profile.V3_0:
                return
            # JSON Schema defines `true` as the empty schema and `false` as its negation.
            empty = Fields({}, value.line)
            value = empty if is_true(value) else Fields({"not": empty}, value.line)
        if not isinstance(value, Fields):
            self.problem(pointer, "must be a mapping", value.line)
            return
        predicate = slot.kind is Kind.SCHEMA and (parent.predicate or slot.key in PREDICATES)
        self.pending.append(Site(pointer, slot.kind, value, slot.key, parent.pointer, predicate))

    def problem(self, pointer: Pointer, detail: str, line: int) -> None:
        self.problems.append(Problem(f"{pointer} {detail}", line))

    def expect(self, site: Site, key: str, shape: type[Items | Fields]) -> None:
        value = site.get(key)
        if value is not None and not isinstance(value, shape):
            name = "list" if shape is Items else "mapping"
            self.problem(child(site.pointer, key), f"must be a {name}", value.line)

    def check_schema(self, site: Site) -> None:
        self.expect(site, "required", Items)
        self.expect(site, "enum", Items)
        self.expect(site, "discriminator", Fields)
        kind, discriminator = site.get("type"), site.get("discriminator")
        names = texts(kind)
        if kind is not None and (not names or not TYPES.issuperset(names)):
            self.problem(child(site.pointer, "type"), "names no JSON Schema type", kind.line)
        if isinstance(discriminator, Fields):
            if string(discriminator.entries.get("propertyName")) is None:
                self.problem(
                    child(site.pointer, "discriminator"), "needs `propertyName`", discriminator.line
                )
            mapping = discriminator.entries.get("mapping")
            for target in filter(is_remote, texts_of_values(mapping)):
                self.miss(UnresolvedReason.REMOTE_DOCUMENT, site, target)
            if mapping is not None and not isinstance(mapping, Fields):
                self.problem(
                    child(site.pointer, "discriminator", "mapping"),
                    "must be a mapping",
                    mapping.line,
                )
        for key in ("$dynamicRef", "$id"):
            value = site.get(key)
            if self.profile is Profile.V3_1 and value is not None:
                self.miss(UnresolvedReason.UNSUPPORTED_FORM, site, f"{key}: {string(value)}")

    def miss(self, reason: UnresolvedReason, site: Site, reference: str) -> None:
        self.unresolved.append(Unresolved(reason, site.pointer, site.node.line, reference))

    def reference(self, site: Site) -> bool:
        """Record the target, and tell whether the reference replaces its siblings."""
        node = site.node.entries["$ref"]
        text = string(node)
        if text is None:
            self.problem(child(site.pointer, "$ref"), "must be a string", node.line)
        elif site.kind not in REFERENCEABLE:
            self.miss(UnresolvedReason.UNSUPPORTED_FORM, site, text)
            return False
        elif not text.startswith("#"):
            self.miss(UnresolvedReason.REMOTE_DOCUMENT, site, text)
        elif text != "#" and not text.startswith("#/"):
            self.miss(UnresolvedReason.UNSUPPORTED_FORM, site, text)
        else:
            self.waiting.append((site, text))
        extended = site.kind is Kind.SCHEMA and self.profile is Profile.V3_1
        return not (extended or site.kind is Kind.PATH_ITEM)

    def local_reference(self, site: Site, text: str) -> None:
        pointer, target = locate(self.root, text)
        known = self.sites.get(pointer)
        if target is None:
            self.miss(UnresolvedReason.MISSING_TARGET, site, text)
        elif known is None or known.kind is not site.kind:
            self.miss(UnresolvedReason.WRONG_KIND, site, text)
        else:
            self.references[site.pointer] = pointer

    def drop_circular_references(self) -> None:
        """Remove each reference in a cycle that reads no nested value, so later walks end."""
        following: defaultdict[Pointer, set[Pointer]] = defaultdict(set)
        leading: defaultdict[Pointer, set[Pointer]] = defaultdict(set)
        nested = (
            (site.holder, pointer)
            for pointer, site in self.sites.items()
            if site.kind is Kind.SCHEMA and site.via in IN_PLACE
        )
        for source, target in (*self.references.items(), *nested):
            following[source].add(target)
            leading[target].add(source)
        ending = acyclic(following, leading) | acyclic(leading, following)
        for source, target in tuple(self.references.items()):
            if source not in ending and target not in ending:
                self.miss(
                    UnresolvedReason.CIRCULAR_ALIAS, self.sites[source], self.references.pop(source)
                )


def acyclic(
    following: Mapping[Pointer, set[Pointer]], leading: Mapping[Pointer, set[Pointer]]
) -> set[Pointer]:
    """Find each position from which every path ends."""
    left = {pointer: len(targets) for pointer, targets in following.items()}
    ended: set[Pointer] = set()
    stack = [pointer for pointer in leading if pointer not in left]
    while stack:
        pointer = stack.pop()
        ended.add(pointer)
        for source in leading.get(pointer, ()):
            left[source] -= 1
            if not left[source]:
                stack.append(source)
    return ended


def locate(root: Fields, reference: str) -> tuple[Pointer, Node | None]:
    """Find a `#/...` reference. The pointer is in the canonical, percent-decoded form."""
    tokens = tokens_of(Pointer(unquote(reference)))
    node: Node | None = root
    for token in tokens:
        match node:
            case Fields():
                node = node.entries.get(token)
            case Items():
                known = token.isdecimal() and int(token) < len(node.values)
                node = node.values[int(token)] if known else None
            case Scalar() | None:
                return child(ROOT, *tokens), None
            case _:
                assert_never(node)
    return child(ROOT, *tokens), node


def parse_contract(document: Node | None) -> Contract:
    if not isinstance(document, Fields) or not {"openapi", "swagger"} & document.entries.keys():
        raise RejectedError(
            Outcome.NOT_OPENAPI, Problem("The document has no top-level `openapi` version")
        )
    declared = document.entries.get("openapi") or document.entries["swagger"]
    version = " ".join(texts(declared))
    supported = re.fullmatch(r"(3\.[01])\.\d+(?:-[0-9A-Za-z.-]+)?", version)
    if supported is None or "openapi" not in document.entries:
        raise RejectedError(
            Outcome.UNSUPPORTED_VERSION,
            Problem(f"Version {version!r} is not 3.0.x or 3.1.x", declared.line),
        )
    return Indexer(document, Profile(supported[1])).index(version)


# --- Findings -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Finding:
    rule: Rule
    pointer: Pointer
    line: int
    message: str


class Settled(StrEnum):
    """A fact that the enclosing schema already decides for its `oneOf` or `anyOf` branches."""

    OBJECT = "OBJECT"
    STRING = "STRING"
    NUMBER = "NUMBER"


@dataclass(frozen=True, slots=True)
class Group:
    """One schema with every schema that applies to the same value through $ref and allOf."""

    members: tuple[Site, ...]
    complete: bool

    def declaring(self, *types: str) -> Site | None:
        wanted = set(types)
        return next((site for site in self.members if wanted & set(texts(site.get("type")))), None)

    def alternatives(self, *keys: str) -> Iterator[tuple[Pointer, ...]]:
        for site in self.members:
            for key in keys:
                value = site.get(key)
                if isinstance(value, Items) and value.values:
                    yield tuple(child(site.pointer, key, n) for n in range(len(value.values)))

    def requires(self, name: str) -> bool:
        return any(name in texts(site.get("required")) for site in self.members)


ANNOTATIONS = frozenset(
    {
        *("title", "description", "default", "example", "examples", "deprecated"),
        *("readOnly", "writeOnly", "externalDocs", "xml", "nullable", "$comment"),
        *("$schema", "$anchor", "$defs", "definitions"),
    }
)
STRING_KEYS = {
    Profile.V3_0: ("format", "pattern", "enum", "maxLength"),
    # 3.1 describes the 3.0 formats `byte` and `binary` with the content keywords.
    Profile.V3_1: (
        *("format", "pattern", "enum", "const", "maxLength"),
        *("contentEncoding", "contentMediaType"),
    ),
}
NUMBER_KEYS = {
    Profile.V3_0: ("minimum", "maximum", "multipleOf", "enum"),
    Profile.V3_1: (
        *("minimum", "maximum", "multipleOf", "enum", "const"),
        *("exclusiveMinimum", "exclusiveMaximum"),
    ),
}


class Extras(StrEnum):
    """What a schema says about properties that it does not name."""

    CLOSED = "CLOSED"
    TYPED = "TYPED"
    OPEN = "OPEN"


@dataclass(slots=True)
class SchemaRules:
    """Evaluate the schemas that describe a value. Each one is reported once."""

    contract: Contract
    findings: list[Finding] = field(default_factory=list)
    groups: dict[Pointer, Group] = field(default_factory=dict)
    visited: set[tuple[Pointer, frozenset[Settled]]] = field(default_factory=set)
    grouped: set[Pointer] = field(default_factory=set)
    pending: list[tuple[Pointer, frozenset[Settled]]] = field(default_factory=list)
    answers: dict[tuple[Pointer, Callable[[Site], bool]], bool] = field(default_factory=dict)

    # Composition

    def alias(self, pointer: Pointer) -> Pointer:
        """Follow a reference or one-branch allOf that adds only annotations."""
        seen: set[Pointer] = set()
        while pointer not in seen and pointer in self.contract.sites:
            seen.add(pointer)
            keys = assertions(self.contract.sites[pointer])
            target = self.contract.references.get(pointer)
            single = child(pointer, "allOf", 0)
            if target is not None and (keys == {"$ref"} or self.contract.profile is Profile.V3_0):
                pointer = target
            elif (
                keys == {"allOf"}
                and single in self.contract.sites
                and child(pointer, "allOf", 1) not in self.contract.sites
            ):
                pointer = single
        return pointer

    def group(self, pointer: Pointer) -> Group:
        known = self.groups.get(pointer)
        if known is not None:
            return known
        members: dict[Pointer, Site] = {}
        complete = True
        stack = [pointer]
        while stack:
            current = stack.pop()
            site = self.contract.sites.get(current)
            if site is None or current in members:
                continue
            members[current] = site
            if "$ref" in site.node.entries:
                target = self.contract.references.get(current)
                complete = complete and target is not None
                stack.extend([] if target is None else [target])
            branches = site.get("allOf")
            if isinstance(branches, Items):
                stack.extend(
                    child(current, "allOf", number)
                    for number in reversed(range(len(branches.values)))
                )
        # OpenAPI 3.0 ignores each sibling of `$ref`.
        ignored = self.contract.profile is Profile.V3_0
        found = Group(
            tuple(
                site for site in members.values() if not (ignored and "$ref" in site.node.entries)
            ),
            complete,
        )
        self.groups[pointer] = found
        return found

    def holds(self, pointer: Pointer, test: Callable[[Site], bool]) -> bool:
        """Test one member, or all alternatives. An unresolved part gets no finding."""
        known = self.answers.get((pointer, test))
        if known is not None:
            return known
        group = self.group(pointer)
        answer = (
            not group.complete
            or any(test(site) for site in group.members)
            or any(
                all(self.holds(branch, test) for branch in branches)
                for branches in group.alternatives("oneOf", "anyOf")
            )
        )
        self.answers[pointer, test] = answer
        return answer

    def accepts_anything(self, pointer: Pointer) -> bool:
        group = self.group(pointer)
        return group.complete and all(
            assertions(site) <= {"$ref", "allOf"} for site in group.members
        )

    def extras(self, site: Site) -> Extras:
        keys = EXTRAS if self.contract.profile is Profile.V3_1 else EXTRAS[:1]
        if any(is_false(site.get(key)) for key in keys):
            return Extras.CLOSED
        typed = any(
            isinstance(site.get(key), Fields)
            and not self.accepts_anything(child(site.pointer, key))
            for key in keys
        )
        return Extras.TYPED if typed else Extras.OPEN

    def bounds_object(self, site: Site) -> bool:
        return excludes(site, "object") or self.extras(site) is not Extras.OPEN

    def constrains_string(self, site: Site) -> bool:
        if excludes(site, "string"):
            return True
        minimum = texts(site.get("minLength"))
        keys = STRING_KEYS[self.contract.profile]
        return any(key in site.node.entries for key in keys) or minimum not in {(), ("0",)}

    def constrains_number(self, site: Site) -> bool:
        keys = NUMBER_KEYS[self.contract.profile]
        return excludes(site, "number", "integer") or any(key in site.node.entries for key in keys)

    # Traversal

    def run(self) -> list[Finding]:
        schemas = tuple(self.contract.of_kind(Kind.SCHEMA))
        uses: defaultdict[Pointer, set[str]] = defaultdict(set)
        for source, target in self.contract.references.items():
            uses[target].add(self.contract.sites[source].via)
        for site in schemas:
            only_branch = (uses[site.pointer] or {""}) <= BRANCHES
            if site.via == "schema" or (site.via == "schemas" and not only_branch):
                self.pending.append((site.pointer, frozenset()))
        self.drain()
        for site in schemas:
            if site.via == "schemas" and site.pointer not in self.grouped:
                self.pending.append((site.pointer, frozenset()))
                self.drain()
        for site in schemas:
            if not site.predicate:
                self.null_rules(site)
                UnionRules(self, site).run()
        return self.findings

    def drain(self) -> None:
        while self.pending:
            pointer, settled = self.pending.pop()
            pointer = self.alias(pointer)
            if pointer in self.contract.sites and (pointer, settled) not in self.visited:
                self.visited.add((pointer, settled))
                self.evaluate(pointer, settled)

    def report(self, rule: Rule, site: Site, message: str) -> None:
        self.findings.append(Finding(rule, site.pointer, site.node.line, message))

    def evaluate(self, pointer: Pointer, settled: frozenset[Settled]) -> None:
        group = self.group(pointer)
        self.grouped.update(site.pointer for site in group.members)
        root = self.contract.sites[pointer]
        self.object_rules(root, group, settled)
        self.scalar_rules(root, group, settled)
        self.closure_conflicts(root, group)
        self.queue_children(group)
        inherited = set(settled)
        if any(
            site.get("properties") or self.extras(site) is not Extras.OPEN for site in group.members
        ):
            inherited.add(Settled.OBJECT)
        if group.declaring("string") or any(map(self.constrains_string, group.members)):
            inherited.add(Settled.STRING)
        if group.declaring("number", "integer") or any(map(self.constrains_number, group.members)):
            inherited.add(Settled.NUMBER)
        for branches in group.alternatives("oneOf", "anyOf"):
            self.pending.extend((branch, frozenset(inherited)) for branch in branches)

    def queue_children(self, group: Group) -> None:
        fresh: frozenset[Settled] = frozenset()
        for site in group.members:
            for key in ("properties", "patternProperties"):
                names = entries(site.get(key))
                self.pending.extend((child(site.pointer, key, name), fresh) for name in names)
            values = site.get("prefixItems")
            if isinstance(values, Items):
                self.pending.extend(
                    (child(site.pointer, "prefixItems", number), fresh)
                    for number in range(len(values.values))
                )
            for key in ("items", "unevaluatedItems", "propertyNames", "contentSchema"):
                self.pending.append((child(site.pointer, key), fresh))
            for key in EXTRAS:
                extra = child(site.pointer, key)
                if extra in self.contract.sites and not self.accepts_anything(extra):
                    self.pending.append((extra, fresh))
            branch = frozenset(Settled)
            self.pending.extend((child(site.pointer, key), branch) for key in ("then", "else"))
            self.pending.extend(
                (child(site.pointer, "dependentSchemas", name), branch)
                for name in entries(site.get("dependentSchemas"))
            )

    # Rules

    def object_rules(self, root: Site, group: Group, settled: frozenset[Settled]) -> None:
        if not group.complete:
            return
        self.map_rules(group)
        if Settled.OBJECT in settled:
            return
        owners = [site for site in group.members if entries(site.get("properties"))]
        bounded = self.holds(root.pointer, self.bounds_object)
        if owners and not bounded:
            target = owners[0] if len(owners) == 1 else root
            composed = len(owners) > 1
            advice = "The object accepts undeclared properties"
            if composed and self.contract.profile is Profile.V3_0:
                advice += "; OpenAPI 3.0 cannot close an allOf, so declare one closed object"
            elif composed:
                advice += "; close the composed schema with `unevaluatedProperties: false`"
            self.report(Rule.OPEN_OBJECT, target, advice)
        declared = group.declaring("object")
        shaped = self.holds(root.pointer, says_object_shape)
        if declared is not None and not owners and not bounded and not shaped:
            self.report(Rule.CATCH_ALL_SCHEMA, declared, "The schema accepts any object")
        elif not settled and self.accepts_anything(root.pointer):
            self.report(Rule.CATCH_ALL_SCHEMA, root, "The schema accepts any value")

    def map_rules(self, group: Group) -> None:
        if self.contract.profile is Profile.V3_0:
            return
        keyed = any(
            site.get("propertyNames") or site.get("patternProperties") for site in group.members
        )
        closed = any(self.extras(site) is Extras.CLOSED for site in group.members)
        for site in group.members:
            if self.extras(site) is Extras.TYPED and not keyed and not closed:
                self.report(
                    Rule.UNCONSTRAINED_MAP_KEYS, site, "The map types its values but not its keys"
                )

    def scalar_rules(self, root: Site, group: Group, settled: frozenset[Settled]) -> None:
        text = group.declaring("string")
        if (
            text
            and Settled.STRING not in settled
            and not self.holds(root.pointer, self.constrains_string)
        ):
            self.report(
                Rule.UNCONSTRAINED_STRING,
                text,
                "The string has no format, pattern, finite value, or length bound",
            )
        number = group.declaring("number", "integer")
        if (
            number
            and Settled.NUMBER not in settled
            and not self.holds(root.pointer, self.constrains_number)
        ):
            self.report(
                Rule.UNCONSTRAINED_NUMBER,
                number,
                "The number has no bound, multiple, or finite value; `format` sets none",
            )
        array = group.declaring("array")
        if array and not self.holds(root.pointer, says_items):
            self.report(Rule.ARRAY_WITHOUT_ITEMS, array, "The array accepts items of any type")

    def closure_conflicts(self, root: Site, group: Group) -> None:
        alternatives = [
            branch for branches in group.alternatives("oneOf", "anyOf") for branch in branches
        ]
        shared = names_of(group)
        varying = {name for branch in alternatives for name in names_of(self.group(branch))}
        self.conflict(root, group, shared | varying)
        for branch in alternatives:
            if branch in self.contract.sites:
                self.conflict(self.contract.sites[branch], self.group(branch), shared)

    def conflict(self, reported: Site, group: Group, names: set[str]) -> None:
        """Closure sees only its own schema, so it rejects the properties of its siblings."""
        for site in group.members:
            if self.extras(site) is not Extras.CLOSED:
                continue
            rejected = sorted(
                name for name in names - self.visible(site) if not matches_pattern(site, name)
            )
            if rejected:
                self.report(
                    Rule.CLOSED_BRANCH_CONFLICT,
                    reported,
                    f"{site.pointer} closes its shape and rejects {', '.join(rejected)}, "
                    "which the same composition declares",
                )

    def visible(self, site: Site) -> set[str]:
        """Only `unevaluatedProperties` sees through the subschemas of its own object."""
        if is_false(site.get("additionalProperties")):
            return set(entries(site.get("properties")))
        names: set[str] = set()
        seen: set[Pointer] = set()
        stack = [site.pointer]
        while stack:
            pointer = stack.pop()
            if pointer in seen or pointer not in self.contract.sites:
                continue
            seen.add(pointer)
            group = self.group(pointer)
            names |= names_of(group)
            stack.extend(
                branch for branches in group.alternatives("oneOf", "anyOf") for branch in branches
            )
            for member in group.members:
                stack.extend(child(member.pointer, key) for key in ("if", "then", "else"))
                dependent = entries(member.get("dependentSchemas"))
                stack.extend(child(member.pointer, "dependentSchemas", name) for name in dependent)
        return names

    def null_rules(self, site: Site) -> None:
        nullable = is_true(site.get("nullable"))
        kind, values = site.get("type"), site.get("enum")
        typed = "null" in texts(kind)
        listed = isinstance(values, Items) and any(map(is_null, values.values))
        old = self.contract.profile is Profile.V3_0
        if nullable and (not old or "$ref" in site.node.entries):
            reason = "OpenAPI 3.1 has no `nullable`" if not old else "3.0 ignores $ref siblings"
            self.report(Rule.NULL_PROFILE_MISMATCH, site, f"{reason}, so it has no effect")
        elif old and (typed or isinstance(kind, Items)):
            self.report(
                Rule.NULL_PROFILE_MISMATCH, site, "OpenAPI 3.0 has one type and uses `nullable`"
            )
        elif nullable or typed or listed or is_null(site.get("const")):
            self.report(
                Rule.NULL_ADMITTED, site, "The schema admits null; the domain must define it"
            )
        elif is_null(site.get("default")):
            self.report(Rule.NULL_ADMITTED, site, "The default is null")


def assertions(site: Site) -> set[str]:
    return {key for key in site.node.entries if key not in ANNOTATIONS and not key.startswith("x-")}


def names_of(group: Group) -> set[str]:
    return {name for site in group.members for name in entries(site.get("properties"))}


def matches_pattern(site: Site, name: str) -> bool:
    for pattern in entries(site.get("patternProperties")):
        try:
            if re.search(pattern, name):
                return True
        except re.error:
            # Python cannot read this ECMA-262 pattern, so it cannot show a conflict.
            return True
    return False


def excludes(site: Site, *types: str) -> bool:
    """Tell whether a declared type, such as a `null` alternative, rules these types out."""
    declared = texts(site.get("type"))
    return bool(declared) and not set(types) & set(declared)


def says_object_shape(site: Site) -> bool:
    keys = ("patternProperties", "enum", "const")
    return (
        bool(entries(site.get("properties")))
        or excludes(site, "object")
        or any(key in site.node.entries for key in keys)
    )


def says_items(site: Site) -> bool:
    keys = ("items", "prefixItems", "enum", "const")
    return excludes(site, "array") or any(key in site.node.entries for key in keys)


def says_object(site: Site) -> bool:
    return "object" in texts(site.get("type")) or bool(entries(site.get("properties")))


@dataclass(frozen=True, slots=True)
class Tag:
    """What the schemas above and in one variant say about the discriminator property."""

    declared: bool = False
    required: bool = False
    values: frozenset[str] | None = None


@dataclass(frozen=True, slots=True)
class UnionRules:
    """Check the variants and the discriminator that one schema declares."""

    schemas: SchemaRules
    site: Site

    def run(self) -> None:
        discriminator = self.site.get("discriminator")
        own = Group((self.site,), complete=True)
        if not isinstance(discriminator, Fields):
            for branches in own.alternatives("oneOf"):
                self.family(branches)
            return
        name = string(discriminator.entries.get("propertyName"))
        if name is None:
            return
        mapping = entries(discriminator.entries.get("mapping"))
        branches = tuple(branch for found in own.alternatives("oneOf", "anyOf") for branch in found)
        targets = self.targets(mapping, branches)
        if not branches:
            _ = self.presence(self.site, name, self.tag(Tag(), name, self.site.pointer))
        for branch in branches:
            if branch in self.schemas.contract.sites and not self.only_null(branch):
                self.variant(branch, name, targets)

    def only_null(self, branch: Pointer) -> bool:
        return any(
            texts(site.get("type")) == ("null",) for site in self.schemas.group(branch).members
        )

    def family(self, branches: tuple[Pointer, ...]) -> None:
        objects = [
            branch
            for branch in branches
            if self.schemas.group(branch).complete and self.schemas.holds(branch, says_object)
        ]
        if len(objects) >= MINIMUM_FAMILY:
            self.schemas.report(
                Rule.ONE_OF_WITHOUT_DISCRIMINATOR,
                self.site,
                f"{len(objects)} object variants have no discriminator",
            )

    def targets(
        self, mapping: dict[str, Node], branches: tuple[Pointer, ...]
    ) -> dict[Pointer, set[str]]:
        contract = self.schemas.contract
        members = self.members(branches)
        found: defaultdict[Pointer, set[str]] = defaultdict(set)
        for value, node in mapping.items():
            text = string(node) or ""
            named = child(ROOT, "components", "schemas", text)
            pointer = locate(contract.root, text)[0] if text.startswith("#") else named
            target = contract.sites.get(pointer)
            entry = Site(
                child(self.site.pointer, "discriminator", "mapping", value),
                Kind.SCHEMA,
                Fields({}, node.line),
                "mapping",
                self.site.pointer,
                predicate=False,
            )
            if is_remote(text):
                continue
            if target is None or target.kind is not Kind.SCHEMA:
                self.schemas.report(
                    Rule.DISCRIMINATOR_MAPPING_TARGET, entry, f"{text!r} names no schema"
                )
            elif branches and self.schemas.alias(pointer) not in members:
                self.schemas.report(
                    Rule.DISCRIMINATOR_MAPPING_TARGET, entry, f"{text!r} is no variant of the union"
                )
            else:
                found[self.schemas.alias(pointer)].add(value)
        return found

    def members(self, branches: tuple[Pointer, ...]) -> set[Pointer]:
        found: set[Pointer] = set()
        stack = list(branches)
        while stack:
            pointer = self.schemas.alias(stack.pop())
            if pointer not in found:
                found.add(pointer)
                nested = self.schemas.group(pointer).alternatives("oneOf", "anyOf")
                stack.extend(branch for group in nested for branch in group)
        return found

    def tag(self, outer: Tag, name: str, pointer: Pointer) -> Tag:
        group = self.schemas.group(pointer)
        values = outer.values if outer.values is not None else self.values(name, group.members)
        return Tag(
            outer.declared or name in names_of(group),
            outer.required or group.requires(name),
            values,
        )

    def leaves(self, branch: Pointer, name: str) -> Iterator[Tag | None]:
        """Yield what each final variant says, or None for one with an unresolved part."""
        stack = [(branch, self.tag(Tag(), name, self.site.pointer))]
        seen: set[tuple[Pointer, Tag]] = set()
        while stack:
            pointer, outer = stack.pop()
            if (pointer, outer) in seen:
                continue
            seen.add((pointer, outer))
            group = self.schemas.group(pointer)
            if not group.complete:
                yield None
                continue
            tag = self.tag(outer, name, pointer)
            nested = [item for found in group.alternatives("oneOf", "anyOf") for item in found]
            if not nested:
                yield tag
            stack.extend((item, tag) for item in nested)

    def presence(self, reported: Site, name: str, tag: Tag) -> bool:
        if not tag.declared:
            rule, detail = Rule.DISCRIMINATOR_PROPERTY_MISSING, "does not declare"
        elif not tag.required:
            rule, detail = Rule.DISCRIMINATOR_PROPERTY_OPTIONAL, "does not require"
        else:
            return True
        subject = self.schemas.alias(reported.pointer)
        self.schemas.report(rule, reported, f"{subject} {detail} the discriminator {name!r}")
        return tag.declared

    def variant(
        self, branch: Pointer, name: str, targets: Mapping[Pointer, AbstractSet[str]]
    ) -> None:
        reported = self.schemas.contract.sites[branch]
        subject = self.schemas.alias(branch)
        leaves = tuple(self.leaves(branch, name))
        for tag in leaves:
            if tag is None or not self.presence(reported, name, tag):
                continue
            if tag.values is None:
                self.schemas.report(
                    Rule.DISCRIMINATOR_VALUE_OPEN,
                    reported,
                    f"{subject} does not fix {name!r} with `const` or `enum`",
                )
            elif len(leaves) == 1:
                self.compare(reported, subject, tag.values, targets.get(subject, NO_NAMES))

    def compare(
        self, reported: Site, subject: Pointer, values: AbstractSet[str], mapped: AbstractSet[str]
    ) -> None:
        path = tokens_of(subject)
        if path[:-1] != ["components", "schemas"]:
            return
        # Without a mapping entry, the discriminator value is the component name.
        expected = mapped or {path[-1]}
        if not (expected <= values <= expected | {path[-1]}):
            self.schemas.report(
                Rule.DISCRIMINATOR_VALUE_MISMATCH,
                reported,
                f"{subject} permits {sorted(values)}, but the discriminator selects it for "
                f"{sorted(expected)}",
            )

    def values(self, name: str, members: tuple[Site, ...]) -> frozenset[str] | None:
        """Return the finite values, or None when a schema leaves the value open."""
        for site in members:
            if name not in entries(site.get("properties")):
                continue
            group = self.schemas.group(child(site.pointer, "properties", name))
            for declared in group.members:
                constant = declared.get("const")
                if constant is not None and self.schemas.contract.profile is Profile.V3_1:
                    return frozenset(texts(constant))
                if isinstance(declared.get("enum"), Items):
                    return frozenset(texts(declared.get("enum")))
        return None


@dataclass(slots=True)
class OperationRules:
    contract: Contract
    findings: list[Finding] = field(default_factory=list)

    def run(self) -> list[Finding]:
        self.identities()
        for site in self.contract.of_kind(Kind.PARAMETER):
            self.parameter(site)
        self.security()
        for method, operation in self.client_operations():
            self.responses(method, operation)
        body_rules = {Rule.ERROR_RESPONSE_WITHOUT_SCHEMA, Rule.NO_CONTENT_WITH_BODY}
        reported = {finding.pointer for finding in self.findings if finding.rule in body_rules}
        for kind in (Kind.REQUEST_BODY, Kind.RESPONSE):
            for site in self.contract.of_kind(kind):
                if site.pointer not in reported:
                    self.json_bodies(site)
        return self.findings

    def report(self, rule: Rule, pointer: Pointer, line: int, message: str) -> None:
        self.findings.append(Finding(rule, pointer, line, message))

    def identities(self) -> None:
        first: dict[str, Pointer] = {}
        operations = sorted(self.contract.of_kind(Kind.OPERATION), key=lambda item: item.node.line)
        for site in operations:
            name = string(site.get("operationId"))
            if not name:
                self.report(
                    Rule.OPERATION_ID_MISSING, site.pointer, site.node.line, "No `operationId`"
                )
            elif name in first:
                self.report(
                    Rule.OPERATION_ID_DUPLICATE,
                    site.pointer,
                    site.node.line,
                    f"{first[name]} also uses {name!r}",
                )
            else:
                first[name] = site.pointer

    def parameter(self, site: Site) -> None:
        if "$ref" in site.node.entries:
            return
        name = string(site.get("name"))
        if string(site.get("in")) == "path" and not is_true(site.get("required")):
            self.report(
                Rule.PATH_PARAMETER_OPTIONAL,
                site.pointer,
                site.node.line,
                f"Path parameter {name!r} needs `required: true`",
            )
        if not {"schema", "content"} & site.node.entries.keys():
            self.report(
                Rule.PARAMETER_WITHOUT_SCHEMA,
                site.pointer,
                site.node.line,
                f"Parameter {name!r} has no schema",
            )

    def json_bodies(self, site: Site) -> None:
        for media, node in entries(site.get("content")).items():
            essence = media.partition(";")[0].strip().lower()
            if essence.endswith(("/json", "+json")) and "schema" not in entries(node):
                self.report(
                    Rule.JSON_BODY_WITHOUT_SCHEMA,
                    child(site.pointer, "content", media),
                    node.line,
                    f"{media} has no schema",
                )

    def security(self) -> None:
        components = entries(self.contract.root.entries.get("components"))
        known = entries(components.get("securitySchemes")).keys()
        for site in (self.contract.sites[ROOT], *self.contract.of_kind(Kind.OPERATION)):
            value = site.get("security")
            requirements = value.values if isinstance(value, Items) else ()
            for number, requirement in enumerate(requirements):
                for name in entries(requirement).keys() - known:
                    self.report(
                        Rule.SECURITY_SCHEME_UNDEFINED,
                        child(site.pointer, "security", number, name),
                        requirement.line,
                        f"`components.securitySchemes` does not define {name!r}",
                    )

    def client_operations(self) -> Iterator[tuple[str, Site]]:
        for path in entries(self.contract.root.entries.get("paths")):
            pointer = child(ROOT, "paths", path)
            while pointer in self.contract.sites:
                for method in METHODS:
                    operation = self.contract.sites.get(child(pointer, method))
                    if operation is not None:
                        yield method, operation
                pointer = self.contract.references.get(pointer, Pointer(""))

    def responses(self, method: str, operation: Site) -> None:
        statuses = [
            status for status in entries(operation.get("responses")) if not status.startswith("x-")
        ]
        errors = [status for status in statuses if re.fullmatch(r"[45].*|default", status)]
        if not errors:
            self.report(
                Rule.ERROR_RESPONSE_MISSING,
                operation.pointer,
                operation.node.line,
                "The operation declares no 4XX, 5XX, or default response",
            )
        for status in statuses:
            site = self.contract.resolve(child(operation.pointer, "responses", status))
            if site is None:
                continue
            content = entries(site.get("content"))
            if status == "204" and content:
                self.report(
                    Rule.NO_CONTENT_WITH_BODY,
                    site.pointer,
                    site.node.line,
                    "A 204 response declares a body",
                )
            # A HEAD response never has a body.
            typed = content and all("schema" in entries(media) for media in content.values())
            if status in errors and method != "head" and not typed:
                self.report(
                    Rule.ERROR_RESPONSE_WITHOUT_SCHEMA,
                    site.pointer,
                    site.node.line,
                    f"Error response {status} has no typed body",
                )


# --- Owners ---------------------------------------------------------------------------


def owner_of(pointer: Pointer) -> Pointer:
    """Name the operation, path item, or component that contains a pointer."""
    tokens = tokens_of(pointer)
    match tokens:
        case ["components", kind, name, *_]:
            return child(ROOT, "components", kind, name)
        case ["paths" | "webhooks" as section, path, method, *_] if method in METHODS:
            return child(ROOT, section, path, method)
        case ["paths" | "webhooks" as section, path, *_]:
            return child(ROOT, section, path)
        case _:
            return ROOT


@dataclass(frozen=True, slots=True)
class Users:
    operations: tuple[str, ...]
    components: tuple[Pointer, ...]


def label(owner: Pointer) -> str | None:
    match tokens_of(owner):
        case ["paths", path, method]:
            return f"{method.upper()} {path}"
        case ["webhooks", name, method]:
            return f"{method.upper()} webhook {name}"
        case _:
            return None


def users_of(contract: Contract, owners: Iterable[Pointer]) -> dict[Pointer, Users]:
    referrers: defaultdict[Pointer, set[Pointer]] = defaultdict(set)
    for source, target in contract.references.items():
        referrers[owner_of(target)].add(owner_of(source))
    # An operation uses what its path item declares.
    for operation in contract.of_kind(Kind.OPERATION):
        owner = owner_of(operation.pointer)
        item = Pointer(owner.rpartition("/")[0])
        if label(owner) is not None:
            referrers[item].add(owner)
    found: dict[Pointer, Users] = {}
    for owner in owners:
        reached: set[Pointer] = set()
        stack = [owner]
        while stack:
            current = stack.pop()
            if current not in reached:
                reached.add(current)
                stack.extend(referrers[current])
        direct = referrers[owner] - {owner}
        found[owner] = Users(
            tuple(sorted(name for item in reached if (name := label(item)) is not None)),
            tuple(sorted(item for item in direct if item.startswith("#/components/"))),
        )
    return found


# --- Acceptances ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Acceptance:
    rule: Rule
    pointer: Pointer
    reason: str
    line: int


def parse_acceptances(document: Node | None) -> tuple[Acceptance, ...]:
    if not isinstance(document, Items):
        raise RejectedError(
            Outcome.INVALID_ACCEPTANCE, Problem("The file must be a list of acceptances")
        )
    accepted: dict[tuple[Rule, Pointer], Acceptance] = {}
    problems: list[Problem] = []
    for item in document.values:
        fields = entries(item)
        rule, pointer, reason = (string(fields.get(key)) for key in ("rule", "pointer", "reason"))
        if fields.keys() != {"rule", "pointer", "reason"} or not (rule and pointer and reason):
            problems.append(
                Problem("An acceptance has exactly `rule`, `pointer`, and `reason`", item.line)
            )
        elif rule not in Rule.__members__:
            problems.append(Problem(f"Unknown rule {rule!r}", item.line))
        elif not reason.strip():
            problems.append(Problem("The reason is blank", item.line))
        elif (Rule(rule), Pointer(pointer)) in accepted:
            problems.append(Problem(f"Repeated acceptance of {rule} at {pointer}", item.line))
        else:
            entry = Acceptance(Rule(rule), Pointer(pointer), reason, item.line)
            accepted[entry.rule, entry.pointer] = entry
    if problems:
        raise RejectedError(Outcome.INVALID_ACCEPTANCE, *problems)
    return tuple(accepted.values())


def read_acceptances(path: Path | None) -> tuple[Acceptance, ...]:
    if path is None:
        return ()
    try:
        return parse_acceptances(read_document(path))
    except RejectedError as error:
        raise RejectedError(Outcome.INVALID_ACCEPTANCE, *error.problems) from error


# --- Report ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Examination:
    contract: Contract
    findings: tuple[Finding, ...]
    accepted: tuple[tuple[Finding, str], ...]
    unused: tuple[Acceptance, ...]

    @property
    def outcome(self) -> Outcome:
        if self.contract.unresolved:
            return Outcome.UNRESOLVED_REFERENCES
        kinds = {site.kind for site in self.contract.sites.values()}
        if not kinds & {Kind.OPERATION, Kind.SCHEMA}:
            return Outcome.EMPTY_CONTRACT
        return Outcome.FINDINGS if self.findings or self.unused else Outcome.CLEAN


def examine(contract: Contract, acceptances: tuple[Acceptance, ...]) -> Examination:
    found = (*OperationRules(contract).run(), *SchemaRules(contract).run())
    unique: dict[tuple[Rule, Pointer], Finding] = {}
    for finding in sorted(found, key=lambda item: (item.line, item.pointer, item.rule)):
        _ = unique.setdefault((finding.rule, finding.pointer), finding)
    reasons = {(item.rule, item.pointer): item.reason for item in acceptances}
    return Examination(
        contract,
        tuple(finding for key, finding in unique.items() if key not in reasons),
        tuple((finding, reasons[key]) for key, finding in unique.items() if key in reasons),
        tuple(item for item in acceptances if (item.rule, item.pointer) not in unique),
    )


def finding_json(finding: Finding) -> dict[str, object]:
    return {
        "rule": finding.rule,
        "axis": axis_of(finding.rule),
        "pointer": finding.pointer,
        "line": finding.line,
        "owner": owner_of(finding.pointer),
        "message": finding.message,
    }


def examination_json(examination: Examination) -> dict[str, object]:
    contract = examination.contract
    unused = [
        {
            "rule": "UNUSED_ACCEPTANCE",
            "axis": None,
            "pointer": item.pointer,
            "line": item.line,
            "owner": owner_of(item.pointer),
            "message": f"Line {item.line} of the acceptance file accepts {item.rule}, "
            "which the document no longer has here",
        }
        for item in examination.unused
    ]
    counts = Counter(finding.rule.value for finding in examination.findings)
    counts.update("UNUSED_ACCEPTANCE" for _ in unused)
    reported = (*examination.findings, *(finding for finding, _ in examination.accepted))
    owners = sorted({owner_of(finding.pointer) for finding in reported})
    return {
        "openapi": contract.version,
        "operations": sum(1 for _ in contract.of_kind(Kind.OPERATION)),
        "component_schemas": sum(
            1 for site in contract.of_kind(Kind.SCHEMA) if site.via == "schemas"
        ),
        "counts": dict(sorted(counts.items())),
        "unresolved": [
            {
                "reason": item.reason,
                "pointer": item.pointer,
                "line": item.line,
                "reference": item.reference,
            }
            for item in contract.unresolved
        ],
        "findings": [*(finding_json(finding) for finding in examination.findings), *unused],
        "accepted": [
            {**finding_json(finding), "reason": reason} for finding, reason in examination.accepted
        ],
        "owners": {
            owner: {"operations": users.operations, "components": users.components}
            for owner, users in users_of(contract, owners).items()
        },
    }


def exit_code(outcome: Outcome) -> int:
    match outcome:
        case Outcome.CLEAN:
            return 0
        case Outcome.FINDINGS:
            return 1
        case (
            Outcome.EMPTY_CONTRACT
            | Outcome.UNRESOLVED_REFERENCES
            | Outcome.NOT_OPENAPI
            | Outcome.UNSUPPORTED_VERSION
            | Outcome.UNREADABLE_INPUT
            | Outcome.MALFORMED_INPUT
            | Outcome.INVALID_ACCEPTANCE
            | Outcome.INVALID_ARGUMENTS
        ):
            return 2
        case _:
            assert_never(outcome)


class Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        raise RejectedError(Outcome.INVALID_ARGUMENTS, Problem(message))


def run(argv: Sequence[str] | None) -> tuple[Outcome, dict[str, object]]:
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    _ = parser.add_argument("document", type=Path, help="an OpenAPI document in YAML or JSON")
    _ = parser.add_argument(
        "--accept",
        type=Path,
        metavar="FILE",
        help="a YAML or JSON list of {rule, pointer, reason}; each entry accepts one finding",
    )
    try:
        args = parser.parse_args(argv)
        acceptances = read_acceptances(args.accept)
        examination = examine(parse_contract(read_document(args.document)), acceptances)
    except RejectedError as error:
        problems = [{"detail": item.detail, "line": item.line} for item in error.problems]
        return error.outcome, {"problems": problems}
    except RecursionError:
        problem = {"detail": "The schemas nest too deeply to read", "line": None}
        return Outcome.MALFORMED_INPUT, {"problems": [problem]}
    return examination.outcome, examination_json(examination)


def main(argv: Sequence[str] | None = None) -> int:
    outcome, evidence = run(argv)
    print(json.dumps({"schema_version": SCHEMA_VERSION, "type": outcome, **evidence}))
    return exit_code(outcome)


if __name__ == "__main__":
    raise SystemExit(main())
