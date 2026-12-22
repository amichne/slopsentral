"""Each rejected contract is one named mutation of a bundled accepted example."""

import importlib.util
import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, TypedDict, cast

import pytest

SKILL = Path(__file__).resolve().parents[2]
SCRIPT = SKILL / "scripts/openapi_lint.py"
PRIMITIVES = SKILL / "references/constrained-primitives.openapi.yaml"
VARIANTS = SKILL / "references/discriminated-variants.openapi.yaml"
ERRORS = SKILL / "references/typed-errors-and-collections.openapi.yaml"
SCHEMAS = "#/components/schemas"
ORDERS = "#/paths/~1orders/get"


class Linter(Protocol):
    def main(self, argv: Sequence[str]) -> int: ...


class Item(TypedDict):
    rule: str
    axis: str | None
    pointer: str
    line: int
    owner: str
    message: str


class Accepted(Item):
    reason: str


class Unresolved(TypedDict):
    reason: str
    pointer: str
    line: int
    reference: str


class Problem(TypedDict):
    detail: str
    line: int | None


class Owner(TypedDict):
    operations: list[str]
    components: list[str]


class Report(TypedDict, total=False):
    schema_version: int
    type: str
    openapi: str
    operations: int
    component_schemas: int
    counts: dict[str, int]
    findings: list[Item]
    accepted: list[Accepted]
    unresolved: list[Unresolved]
    owners: dict[str, Owner]
    problems: list[Problem]


def load() -> Linter:
    spec = importlib.util.spec_from_file_location("openapi_lint", SCRIPT)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    # Slotted dataclasses look up their own module.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return cast("Linter", cast("object", module))


LINT: Linter = load()


@dataclass(frozen=True, slots=True)
class Run:
    directory: Path
    capture: pytest.CaptureFixture[str]

    def __call__(self, text: str, *arguments: str, name: str = "an API é.yaml") -> Report:
        document = self.directory / name
        _ = document.write_text(text, encoding="utf-8")
        return self.path(document, *arguments)

    def path(self, *arguments: str | Path) -> Report:
        code = LINT.main([str(argument) for argument in arguments])
        report = cast("Report", json.loads(self.capture.readouterr().out))
        assert report["schema_version"] == 1
        assert code == {"CLEAN": 0, "FINDINGS": 1}.get(report["type"], 2)
        return report


@pytest.fixture
def run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Run:
    return Run(tmp_path, capsys)


def mutate(source: Path, *changes: tuple[str, str]) -> str:
    text = source.read_text(encoding="utf-8")
    for old, new in changes:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


def found(report: Report) -> set[tuple[str, str]]:
    return {(item["rule"], item["pointer"]) for item in report["findings"]}


@pytest.mark.parametrize("example", [PRIMITIVES, VARIANTS, ERRORS], ids=lambda path: path.stem)
@pytest.mark.parametrize("version", ["3.1.0", "3.0.3"])
def test_bundled_examples_are_clean(run: Run, example: Path, version: str) -> None:
    report = run(mutate(example, ("openapi: 3.1.0", f"openapi: {version}")))
    assert (report["type"], report["findings"]) == ("CLEAN", [])


@dataclass(frozen=True, slots=True)
class Case:
    source: Path
    changes: tuple[tuple[str, str], ...]
    expected: frozenset[tuple[str, str]] = field(default_factory=frozenset)


def case(name: str, source: Path, *parts: tuple[str, str] | list[tuple[str, str]]) -> object:
    changes = tuple(part for part in parts if isinstance(part, tuple))
    expected = frozenset(pair for part in parts if isinstance(part, list) for pair in part)
    return pytest.param(Case(source, changes, expected), id=name)


V30 = ("openapi: 3.1.0", "openapi: 3.0.3")
CLOSED_BANK = (
    "    BankPaymentMethod:\n      type: object\n      additionalProperties: false\n",
    "    BankPaymentMethod:\n      type: object\n",
)
AMOUNT = (
    '          pattern: "^-?[0-9]+\\\\.[0-9]{2}$"\n          examples:\n            - "1250.00"\n'
)
PAGE_SIZE = "      minimum: 1\n      maximum: 200\n      default: 50\n"
UNAUTHORIZED = '        "401":\n          $ref: "#/components/responses/Unauthorized"\n'
BAD_REQUEST = '        "400":\n          $ref: "#/components/responses/BadRequest"\n'
DISCRIMINATOR = """      discriminator:
        propertyName: type
        mapping:
          CARD: "#/components/schemas/CardPaymentMethod"
          BANK: "#/components/schemas/BankPaymentMethod"
"""
CARD_VALUE = "          enum:\n            - CARD\n"
CARD_REF = '          CARD: "#/components/schemas/CardPaymentMethod"\n'
ERROR_ITEMS = '          items:\n            $ref: "#/components/schemas/FieldError"\n'
SCHEME = "        - bearerAuth:\n"
EXTRA_SCHEMA = "  schemas:\n    TenantId:\n"


def extra(schema: str) -> tuple[str, str]:
    """Add one component to the primitive example."""
    return EXTRA_SCHEMA, f"  schemas:\n{schema}    TenantId:\n"


COMPOSED = """    Composed:
      allOf:
        - $ref: "#/components/schemas/Base"
        - type: object
          properties:
            currency:
              $ref: "#/components/schemas/CurrencyCode"
"""
OPEN_BASE = """    Base:
      type: object
      properties:
        order:
          $ref: "#/components/schemas/OrderId"
"""
CLOSED_BASE = OPEN_BASE + "      additionalProperties: false\n"


@pytest.mark.parametrize(
    "example",
    [
        case(
            "closure removed",
            VARIANTS,
            CLOSED_BANK,
            [("OPEN_OBJECT", f"{SCHEMAS}/BankPaymentMethod")],
        ),
        case(
            "additionalProperties true",
            VARIANTS,
            (CLOSED_BANK[0], CLOSED_BANK[1] + "      additionalProperties: true\n"),
            [("OPEN_OBJECT", f"{SCHEMAS}/BankPaymentMethod")],
        ),
        case(
            "unevaluatedProperties closes 3.1",
            VARIANTS,
            (CLOSED_BANK[0], CLOSED_BANK[1] + "      unevaluatedProperties: false\n"),
        ),
        case(
            "unevaluatedProperties is unknown to 3.0",
            VARIANTS,
            V30,
            (CLOSED_BANK[0], CLOSED_BANK[1] + "      unevaluatedProperties: false\n"),
            [("OPEN_OBJECT", f"{SCHEMAS}/BankPaymentMethod")],
        ),
        case(
            "open composition is one finding",
            PRIMITIVES,
            extra(OPEN_BASE + COMPOSED),
            [("OPEN_OBJECT", f"{SCHEMAS}/Composed")],
        ),
        case(
            "composition closed at its root",
            PRIMITIVES,
            extra(OPEN_BASE + COMPOSED + "      unevaluatedProperties: false\n"),
        ),
        case(
            "closed allOf branch",
            PRIMITIVES,
            extra(CLOSED_BASE + COMPOSED),
            [("CLOSED_BRANCH_CONFLICT", f"{SCHEMAS}/Composed")],
        ),
        case(
            "additionalProperties beside allOf",
            PRIMITIVES,
            extra(OPEN_BASE + COMPOSED + "      additionalProperties: false\n"),
            [("CLOSED_BRANCH_CONFLICT", f"{SCHEMAS}/Composed")],
        ),
        case(
            "one-branch allOf only annotates",
            PRIMITIVES,
            extra(
                CLOSED_BASE
                + '    Wrapped:\n      allOf:\n        - $ref: "#/components/schemas/Base"\n'
            ),
        ),
        case(
            "wrapper of an open composition is no second finding",
            PRIMITIVES,
            extra(
                OPEN_BASE
                + COMPOSED
                + '    Wrapped:\n      allOf:\n        - $ref: "#/components/schemas/Composed"\n'
            ),
            [("OPEN_OBJECT", f"{SCHEMAS}/Composed")],
        ),
        case(
            "component used only by an unread definition",
            PRIMITIVES,
            extra(
                "    Raw:\n      type: string\n    Holder:\n      type: boolean\n      $defs:\n"
                '        Code:\n          allOf:\n            - $ref: "#/components/schemas/Raw"\n'
            ),
            [("UNCONSTRAINED_STRING", f"{SCHEMAS}/Raw")],
        ),
        case(
            "alternatives inside a closed parent stay open",
            PRIMITIVES,
            extra(
                OPEN_BASE
                + "      unevaluatedProperties: false\n      oneOf:\n"
                + "        - required: [order]\n          properties:\n            total:\n"
                + '              $ref: "#/components/schemas/MoneyAmount"\n'
                + "        - required: [order]\n"
            ),
        ),
        case(
            "null alternative does not open an object",
            PRIMITIVES,
            extra(
                "    Price:\n      type: object\n      properties:\n        amount:\n"
                '          maxLength: 9\n      oneOf:\n        - type: "null"\n'
                '        - $ref: "#/components/schemas/MoneyAmount"\n'
            ),
            [("NULL_ADMITTED", f"{SCHEMAS}/Price/oneOf/0")],
        ),
        case(
            "map without value type",
            ERRORS,
            (
                "      additionalProperties:\n        type: string\n        minLength: 1\n        maxLength: 200\n",
                "",
            ),
            [("CATCH_ALL_SCHEMA", f"{SCHEMAS}/Metadata")],
        ),
        case(
            "map without key rule",
            ERRORS,
            ('      propertyNames:\n        pattern: "^[a-z][a-z0-9_]{0,39}$"\n', ""),
            [("UNCONSTRAINED_MAP_KEYS", f"{SCHEMAS}/Metadata")],
        ),
        case(
            "map keys in 3.0, which lacks propertyNames",
            ERRORS,
            V30,
            ('      propertyNames:\n        pattern: "^[a-z][a-z0-9_]{0,39}$"\n', ""),
        ),
        case(
            "string without constraint",
            PRIMITIVES,
            (AMOUNT, ""),
            [("UNCONSTRAINED_STRING", f"{SCHEMAS}/MoneyAmount/properties/amount")],
        ),
        case(
            "minLength zero constrains nothing",
            PRIMITIVES,
            (AMOUNT, "          minLength: 0\n"),
            [("UNCONSTRAINED_STRING", f"{SCHEMAS}/MoneyAmount/properties/amount")],
        ),
        case("minLength one", PRIMITIVES, (AMOUNT, "          minLength: 1\n")),
        case(
            "const is unknown to 3.0",
            PRIMITIVES,
            V30,
            (AMOUNT, '          const: "1.00"\n'),
            [("UNCONSTRAINED_STRING", f"{SCHEMAS}/MoneyAmount/properties/amount")],
        ),
        case(
            "string constrained by every alternative",
            PRIMITIVES,
            (AMOUNT, "          anyOf:\n            - format: ipv4\n            - format: ipv6\n"),
        ),
        case(
            "string open in one alternative",
            PRIMITIVES,
            (AMOUNT, "          anyOf:\n            - format: ipv4\n            - title: Any\n"),
            [("UNCONSTRAINED_STRING", f"{SCHEMAS}/MoneyAmount/properties/amount")],
        ),
        case(
            "parent constrains its string alternatives",
            PRIMITIVES,
            (AMOUNT, "          maxLength: 9\n          anyOf:\n            - type: string\n"),
        ),
        case(
            "3.0 ignores a constraint beside $ref",
            PRIMITIVES,
            V30,
            extra(
                "    Raw:\n      type: string\n    Code:\n      allOf:\n"
                '        - $ref: "#/components/schemas/Raw"\n          maxLength: 9\n'
                "        - example: A1\n"
            ),
            [("UNCONSTRAINED_STRING", f"{SCHEMAS}/Raw")],
        ),
        case(
            "number without bound",
            PRIMITIVES,
            (PAGE_SIZE, "      format: int32\n"),
            [("UNCONSTRAINED_NUMBER", f"{SCHEMAS}/PageSize")],
        ),
        case("number with one bound", PRIMITIVES, (PAGE_SIZE, "      minimum: 1\n")),
        case(
            "array without items",
            ERRORS,
            (ERROR_ITEMS, ""),
            [("ARRAY_WITHOUT_ITEMS", f"{SCHEMAS}/ApiError/properties/fields")],
        ),
        case(
            "array with a true item schema",
            ERRORS,
            (ERROR_ITEMS, "          items: true\n"),
            [("CATCH_ALL_SCHEMA", f"{SCHEMAS}/ApiError/properties/fields/items")],
        ),
        case(
            "alternative types the items of a mixed value",
            PRIMITIVES,
            extra(
                "    Value:\n      type: [string, array]\n      oneOf:\n"
                "        - {type: string, maxLength: 9}\n"
                "        - {type: array, items: {type: string, maxLength: 9}}\n"
            ),
        ),
        case(
            "3.1 null type",
            PRIMITIVES,
            (
                "    PageSize:\n      type: integer\n",
                '    PageSize:\n      type: [integer, "null"]\n',
            ),
            [("NULL_ADMITTED", f"{SCHEMAS}/PageSize")],
        ),
        case(
            "null in a 3.0 type list",
            PRIMITIVES,
            V30,
            (
                "    PageSize:\n      type: integer\n",
                '    PageSize:\n      type: [integer, "null"]\n',
            ),
            [("NULL_PROFILE_MISMATCH", f"{SCHEMAS}/PageSize")],
        ),
        case(
            "3.0 nullable",
            PRIMITIVES,
            V30,
            (PAGE_SIZE, PAGE_SIZE + "      nullable: true\n"),
            [("NULL_ADMITTED", f"{SCHEMAS}/PageSize")],
        ),
        case(
            "nullable has no effect in 3.1",
            PRIMITIVES,
            (PAGE_SIZE, PAGE_SIZE + "      nullable: true\n"),
            [("NULL_PROFILE_MISMATCH", f"{SCHEMAS}/PageSize")],
        ),
        case(
            "null alternative of an object",
            PRIMITIVES,
            extra(
                "    Price:\n      type: object\n      oneOf:\n"
                '        - $ref: "#/components/schemas/MoneyAmount"\n        - type: "null"\n'
            ),
            [("NULL_ADMITTED", f"{SCHEMAS}/Price/oneOf/1")],
        ),
        case(
            "null inside not admits none",
            PRIMITIVES,
            (PAGE_SIZE, PAGE_SIZE + '      not:\n        type: "null"\n'),
        ),
        case(
            "null default",
            PRIMITIVES,
            ("      default: 50\n", "      default: null\n"),
            [("NULL_ADMITTED", f"{SCHEMAS}/PageSize")],
        ),
        case(
            "discriminator removed",
            VARIANTS,
            (DISCRIMINATOR, ""),
            [("ONE_OF_WITHOUT_DISCRIMINATOR", f"{SCHEMAS}/PaymentMethod")],
        ),
        case(
            "anyOf overlap stays a judgment",
            VARIANTS,
            (DISCRIMINATOR, ""),
            ("    PaymentMethod:\n      oneOf:\n", "    PaymentMethod:\n      anyOf:\n"),
        ),
        case(
            "discriminator optional in a variant",
            VARIANTS,
            ("        - type\n        - cardToken\n", "        - cardToken\n"),
            [("DISCRIMINATOR_PROPERTY_OPTIONAL", f"{SCHEMAS}/PaymentMethod/oneOf/0")],
        ),
        case(
            "discriminator missing in a variant",
            VARIANTS,
            ("        type:\n          type: string\n" + CARD_VALUE, ""),
            [("DISCRIMINATOR_PROPERTY_MISSING", f"{SCHEMAS}/PaymentMethod/oneOf/0")],
        ),
        case(
            "discriminator value open",
            VARIANTS,
            (CARD_VALUE, "          minLength: 1\n"),
            [("DISCRIMINATOR_VALUE_OPEN", f"{SCHEMAS}/PaymentMethod/oneOf/0")],
        ),
        case("discriminator value const", VARIANTS, (CARD_VALUE, "          const: CARD\n")),
        case(
            "discriminator value shared by two variants",
            VARIANTS,
            (CARD_VALUE, CARD_VALUE + "            - BANK\n"),
            [("DISCRIMINATOR_VALUE_MISMATCH", f"{SCHEMAS}/PaymentMethod/oneOf/0")],
        ),
        case(
            "two values mapped to one variant",
            VARIANTS,
            (CARD_VALUE, CARD_VALUE + "            - DEBIT\n"),
            (CARD_REF, CARD_REF + CARD_REF.replace("CARD", "DEBIT")),
        ),
        case(
            "mapping by component name",
            VARIANTS,
            (CARD_REF, "          CARD: CardPaymentMethod\n"),
        ),
        case(
            "mapping to a missing schema",
            VARIANTS,
            (CARD_REF, CARD_REF + '          CASH: "#/components/schemas/CashPaymentMethod"\n'),
            [
                (
                    "DISCRIMINATOR_MAPPING_TARGET",
                    f"{SCHEMAS}/PaymentMethod/discriminator/mapping/CASH",
                )
            ],
        ),
        case(
            "mapping to an unknown name",
            VARIANTS,
            (CARD_REF, CARD_REF + "          CASH: CashPaymentMethod\n"),
            [
                (
                    "DISCRIMINATOR_MAPPING_TARGET",
                    f"{SCHEMAS}/PaymentMethod/discriminator/mapping/CASH",
                )
            ],
        ),
        case(
            "mapping to a schema outside the union",
            VARIANTS,
            (CARD_REF, CARD_REF + '          CASH: "#/components/schemas/JobEvent"\n'),
            [
                (
                    "DISCRIMINATOR_MAPPING_TARGET",
                    f"{SCHEMAS}/PaymentMethod/discriminator/mapping/CASH",
                )
            ],
        ),
        case(
            "no error response",
            ERRORS,
            (BAD_REQUEST, ""),
            (UNAUTHORIZED, ""),
            [("ERROR_RESPONSE_MISSING", ORDERS)],
        ),
        case(
            "default is an error response",
            ERRORS,
            (BAD_REQUEST, ""),
            (UNAUTHORIZED, UNAUTHORIZED.replace('"401"', "default")),
        ),
        case(
            "error response without body",
            ERRORS,
            (UNAUTHORIZED, '        "401":\n          description: Unauthorized.\n'),
            [("ERROR_RESPONSE_WITHOUT_SCHEMA", f"{ORDERS}/responses/401")],
        ),
        case(
            "empty JSON error body is one finding",
            ERRORS,
            (
                UNAUTHORIZED,
                '        "401":\n          description: Unauthorized.\n          content:\n'
                "            application/json: {}\n",
            ),
            [("ERROR_RESPONSE_WITHOUT_SCHEMA", f"{ORDERS}/responses/401")],
        ),
        case(
            "HEAD has no error body",
            ERRORS,
            ("    get:\n", "    head:\n"),
            (UNAUTHORIZED, '        "401":\n          description: Unauthorized.\n'),
        ),
        case(
            "204 with a body",
            ERRORS,
            ('        "200":\n', '        "204":\n'),
            [("NO_CONTENT_WITH_BODY", f"{ORDERS}/responses/204")],
        ),
        case(
            "JSON response without schema",
            ERRORS,
            (
                '            application/json:\n              schema:\n                $ref: "#/components/schemas/OrderPage"\n',
                "            application/json: {}\n",
            ),
            [("JSON_BODY_WITHOUT_SCHEMA", f"{ORDERS}/responses/200/content/application~1json")],
        ),
        case(
            "optional path parameter",
            ERRORS,
            ("          in: query\n          required: true\n", "          in: path\n"),
            [("PATH_PARAMETER_OPTIONAL", f"{ORDERS}/parameters/0")],
        ),
        case(
            "parameter without schema",
            ERRORS,
            ('          schema:\n            $ref: "#/components/schemas/CursorToken"\n', ""),
            [("PARAMETER_WITHOUT_SCHEMA", f"{ORDERS}/parameters/2")],
        ),
        case(
            "no operationId",
            ERRORS,
            ("      operationId: listOrders\n", ""),
            [("OPERATION_ID_MISSING", ORDERS)],
        ),
        case(
            "repeated operationId",
            ERRORS,
            (
                "components:\n",
                "  /all-orders:\n    get:\n      operationId: listOrders\n      responses:\n"
                + BAD_REQUEST
                + "components:\n",
            ),
            [("OPERATION_ID_DUPLICATE", "#/paths/~1all-orders/get")],
        ),
        case(
            "undefined security scheme",
            ERRORS,
            (SCHEME, "        - apiKey:\n"),
            [("SECURITY_SCHEME_UNDEFINED", f"{ORDERS}/security/0/apiKey")],
        ),
    ],
)
def test_one_mutation(run: Run, example: Case) -> None:
    report = run(mutate(example.source, *example.changes))
    assert found(report) == example.expected
    assert report["type"] == ("FINDINGS" if example.expected else "CLEAN")


def test_shared_component_is_reported_once_with_its_users(run: Run) -> None:
    text = mutate(
        ERRORS,
        (
            '      type: string\n      pattern: "^req_[0-9A-HJKMNP-TV-Z]{26}$"\n',
            "      type: string\n",
        ),
    )
    report = run(text)
    [finding] = report["findings"]
    assert finding["owner"] == f"{SCHEMAS}/CorrelationId"
    assert finding["axis"] == "SCHEMA_INVARIANTS"
    assert text.splitlines()[finding["line"] - 1] == "    CorrelationId:"
    assert report["owners"] == {
        f"{SCHEMAS}/CorrelationId": {
            "operations": ["GET /orders"],
            "components": [f"{SCHEMAS}/ApiError"],
        }
    }


def test_reference_cycle_ends(run: Run) -> None:
    cyclic = "    Tree:\n      type: object\n      properties:\n        child:\n"
    reference = '          $ref: "#/components/schemas/Tree"\n'
    report = run(mutate(PRIMITIVES, extra(cyclic + reference)))
    assert found(report) == {("OPEN_OBJECT", f"{SCHEMAS}/Tree")}


@pytest.mark.parametrize(
    ("reference", "reason"),
    [
        ("#/components/schemas/Absent", "MISSING_TARGET"),
        ("https://example.com/common.yaml#/Money", "REMOTE_DOCUMENT"),
        ("common.yaml#/Money", "REMOTE_DOCUMENT"),
        ("#/info/title", "WRONG_KIND"),
        ("#money", "UNSUPPORTED_FORM"),
        ("#/components/schemas/Alias", "CIRCULAR_ALIAS"),
    ],
)
def test_unread_part_is_never_clean(run: Run, reference: str, reason: str) -> None:
    report = run(mutate(PRIMITIVES, extra(f'    Alias:\n      $ref: "{reference}"\n')))
    assert (report["type"], report["findings"]) == ("UNRESOLVED_REFERENCES", [])
    assert [
        (item["reason"], item["pointer"], item["reference"]) for item in report["unresolved"]
    ] == [(reason, f"{SCHEMAS}/Alias", reference)]


REFERENCES = {
    "schemas": ("paths/~1a/get/parameters/0/schema", "Name", "Name/properties"),
    "parameters": ("paths/~1a/get/parameters/1", "Page", "Page/schema"),
    "requestBodies": ("paths/~1a/get/requestBody", "Body", "Body/content"),
    "responses": ("paths/~1a/get/responses/default", "Error", "Error/content"),
    "headers": ("components/responses/Error/headers/X-Id", "Id", "Id/schema"),
    "links": ("components/responses/Error/links/next", "Next", "Next/parameters"),
    "examples": ("components/parameters/Page/examples/one", "One", "One/value"),
    "callbacks": ("paths/~1a/get/callbacks/done", "Done", "Done/{$url}/post"),
    "pathItems": ("paths/~1b", "Shared", "Shared/get"),
    "securitySchemes": ("components/securitySchemes/alias", "key", "key/flows"),
}


def referencing(section: str, target: str) -> tuple[str, str]:
    """Build a contract with one reference of each kind, and change the one for `section`."""
    link = {key: f"#/components/{key}/{names[1]}" for key, names in REFERENCES.items()}
    link[section] = f"#/{target}"
    string: dict[str, object] = {"type": "string", "maxLength": 9}
    empty: dict[str, object] = {}
    responses = {"default": {"$ref": "#/components/responses/Error"}}
    contract = {
        "openapi": "3.1.0",
        "info": {"title": "References", "version": "1"},
        "paths": {
            "/a": {
                "get": {
                    "operationId": "a",
                    "parameters": [
                        {"name": "id", "in": "query", "schema": {"$ref": link["schemas"]}},
                        {"$ref": link["parameters"]},
                    ],
                    "requestBody": {"$ref": link["requestBodies"]},
                    "responses": {"default": {"$ref": link["responses"]}},
                    "callbacks": {"done": {"$ref": link["callbacks"]}},
                }
            },
            "/b": {"$ref": link["pathItems"]},
        },
        "components": {
            "schemas": {"Name": {**string, "properties": empty}},
            "parameters": {
                "Page": {
                    "name": "page",
                    "in": "query",
                    "schema": string,
                    "examples": {"one": {"$ref": link["examples"]}},
                }
            },
            "requestBodies": {"Body": {"content": {"application/json": {"schema": string}}}},
            "responses": {
                "Error": {
                    "description": "Error.",
                    "content": {"application/json": {"schema": string}},
                    "headers": {"X-Id": {"$ref": link["headers"]}},
                    "links": {"next": {"$ref": link["links"]}},
                }
            },
            "headers": {"Id": {"schema": string}},
            "links": {"Next": {"operationId": "a", "parameters": empty}},
            "examples": {"One": {"value": {"id": 3}}},
            "callbacks": {
                "Done": {"{$url}": {"post": {"operationId": "done", "responses": responses}}}
            },
            "pathItems": {"Shared": {"get": {"operationId": "b", "responses": responses}}},
            "securitySchemes": {
                "key": {"type": "oauth2", "flows": empty},
                "alias": {"$ref": link["securitySchemes"]},
            },
        },
    }
    return json.dumps(contract), link[section]


@pytest.mark.parametrize("section", REFERENCES)
def test_reference_target_is_an_object_of_its_kind(run: Run, section: str) -> None:
    site, name, inside = REFERENCES[section]
    accepted, _ = referencing(section, f"components/{section}/{name}")
    assert run(accepted)["type"] == "CLEAN"
    other = "components/headers/Id" if section != "headers" else "components/examples/One"
    for target in (f"components/{section}", f"components/{section}/{inside}", "info", other):
        text, reference = referencing(section, target)
        report = run(text)
        assert report["type"] == "UNRESOLVED_REFERENCES", target
        assert [
            (item["reason"], item["pointer"], item["reference"]) for item in report["unresolved"]
        ] == [("WRONG_KIND", f"#/{site}", reference)]


@pytest.mark.parametrize("value", ["true", "false"])
def test_reference_to_a_boolean_schema(run: Run, value: str) -> None:
    schema = f'    Any: {value}\n    Alias:\n      $ref: "#/components/schemas/Any"\n'
    expected = {("CATCH_ALL_SCHEMA", f"{SCHEMAS}/Any")} if value == "true" else set()
    report = run(mutate(PRIMITIVES, extra(schema)))
    assert (report["unresolved"], found(report)) == ([], expected)


@pytest.mark.parametrize(
    ("keyword", "outcome"),
    [("$defs", "CLEAN"), ("definitions", "CLEAN"), ("x-defs", "UNRESOLVED_REFERENCES")],
)
def test_reference_to_a_nested_definition(run: Run, keyword: str, outcome: str) -> None:
    schema = (
        f"    Code:\n      $ref: '{SCHEMAS}/Holder/{keyword}/Code'\n"
        f"    Holder:\n      type: boolean\n      {keyword}:\n        Code: {{enum: [A1]}}\n"
    )
    assert run(mutate(PRIMITIVES, extra(schema)))["type"] == outcome


def test_reference_on_an_object_that_permits_none(run: Run) -> None:
    media = '                $ref: "#/components/schemas/OrderPage"\n'
    moved = '              $ref: "#/components/schemas/OrderPage"\n'
    report = run(mutate(ERRORS, ("              schema:\n" + media, moved)))
    assert [item["reason"] for item in report["unresolved"]] == ["UNSUPPORTED_FORM"]


def ended(path: Path) -> Report:
    """Run in a process, because a lost cycle check never returns."""
    result = subprocess.run(
        [sys.executable, SCRIPT, path], capture_output=True, text=True, check=False, timeout=10
    )
    return cast("Report", json.loads(result.stdout))


SIBLING = ', "summary": "x", "description": "x"'


@pytest.mark.parametrize(
    ("version", "components", "circular"),
    [
        *(
            (
                "3.1.0",
                f'{{"{kind}": {{"A": {{"$ref": "#/components/{kind}/B"{SIBLING}}}, '
                f'"B": {{"$ref": "#/components/{kind}/A"{SIBLING}}}}}}}',
                {f"#/components/{kind}/A", f"#/components/{kind}/B"},
            )
            for kind in REFERENCES
        ),
        (
            "3.0.3",
            '{"schemas": {"A": {"$ref": "#/components/schemas/A", "type": "boolean"}}}',
            {f"{SCHEMAS}/A"},
        ),
        *(
            (
                "3.1.0",
                f'{{"schemas": {{"A": {{"{key}": {value}}}}}}}',
                {f"{SCHEMAS}/A/{key}/{place}".rstrip("/")},
            )
            for key, value, place in (
                ("allOf", '[{"$ref": "#/components/schemas/A"}]', "0"),
                ("oneOf", '[{"$ref": "#/components/schemas/A"}]', "0"),
                ("anyOf", '[{"$ref": "#/components/schemas/A"}]', "0"),
                ("not", '{"$ref": "#/components/schemas/A"}', ""),
                ("then", '{"$ref": "#/components/schemas/A"}', ""),
                ("dependentSchemas", '{"x": {"$ref": "#/components/schemas/A"}}', "x"),
            )
        ),
    ],
)
def test_circular_reference_ends_unresolved(
    tmp_path: Path, version: str, components: str, circular: set[str]
) -> None:
    path = tmp_path / "cycle.json"
    used = ""
    if '"pathItems"' in components:
        used = '"/a": {"$ref": "#/components/pathItems/A"}'
    elif '"responses"' in components:
        used = '"/a": {"get": {"responses": {"default": {"$ref": "#/components/responses/A"}}}}'
    _ = path.write_text(
        f'{{"openapi": "{version}", "paths": {{{used}}}, "components": {components}}}'
    )
    report = ended(path)
    assert report["type"] == "UNRESOLVED_REFERENCES"
    assert {(item["reason"], item["pointer"]) for item in report["unresolved"]} == {
        ("CIRCULAR_ALIAS", pointer) for pointer in circular
    }


@pytest.mark.parametrize(
    "schema",
    [
        '{type: object, additionalProperties: false, properties: {next: {$ref: "%s"}}}',
        '{type: array, items: {$ref: "%s"}}',
        '{type: array, prefixItems: [{$ref: "%s"}]}',
        '{type: object, propertyNames: {maxLength: 9}, additionalProperties: {$ref: "%s"}}',
        '{oneOf: [{type: boolean}, {type: array, items: {$ref: "%s"}}]}',
        '{allOf: [{type: array, items: {anyOf: [{$ref: "%s"}, {type: boolean}]}}]}',
    ],
)
def test_recursive_data_is_legal(run: Run, schema: str) -> None:
    text = f"    Tree: {schema % f'{SCHEMAS}/Tree'}\n"
    assert run(mutate(PRIMITIVES, extra(text)))["type"] == "CLEAN"


def test_shared_alternatives_do_not_multiply(tmp_path: Path) -> None:
    """Forty levels that each use the next one twice have 2**40 paths."""
    schemas: dict[str, object] = {
        f"L{level}": {
            "type": "string",
            "oneOf": [{"$ref": f"{SCHEMAS}/L{level + 1}"}, {"$ref": f"{SCHEMAS}/L{level + 1}"}],
            "discriminator": {"propertyName": "type"},
        }
        for level in range(40)
    }
    schemas["L40"] = {"type": "string"}
    path = tmp_path / "shared.json"
    _ = path.write_text(json.dumps({"openapi": "3.1.0", "components": {"schemas": schemas}}))
    report = ended(path)
    assert report["type"] == "FINDINGS"
    assert ("UNCONSTRAINED_STRING", f"{SCHEMAS}/L0") in found(report)


def test_too_deep_composition_is_named(tmp_path: Path) -> None:
    schemas: dict[str, object] = {
        f"L{level}": {"oneOf": [{"$ref": f"{SCHEMAS}/L{level + 1}"}]} for level in range(3000)
    }
    schemas["L3000"] = {"type": "boolean"}
    schemas["L0"] = {"type": "string", "oneOf": [{"$ref": f"{SCHEMAS}/L1"}]}
    path = tmp_path / "deep.json"
    _ = path.write_text(json.dumps({"openapi": "3.1.0", "components": {"schemas": schemas}}))
    assert ended(path)["type"] == "MALFORMED_INPUT"


def test_remote_mapping_is_unread(run: Run) -> None:
    remote = CARD_REF + "          CASH: cash.yaml#/Cash\n"
    report = run(mutate(VARIANTS, (CARD_REF, remote)))
    assert (report["type"], report["findings"]) == ("UNRESOLVED_REFERENCES", [])
    assert [item["reference"] for item in report["unresolved"]] == ["cash.yaml#/Cash"]


def test_reference_to_an_inline_schema(run: Run) -> None:
    amount = f"{SCHEMAS}/MoneyAmount/properties/amount"
    schema = f'    Price:\n      $ref: "{amount}"\n'
    assert run(mutate(PRIMITIVES, extra(schema)))["type"] == "CLEAN"
    report = run(mutate(PRIMITIVES, extra(schema), (AMOUNT, "")))
    assert found(report) == {("UNCONSTRAINED_STRING", amount)}


def test_absence_is_not_reported_beside_an_unread_part(run: Run) -> None:
    schema = '    Code:\n      type: string\n      allOf:\n        - $ref: "common.yaml#/Code"\n'
    report = run(mutate(PRIMITIVES, extra(schema)))
    assert (report["type"], report["findings"]) == ("UNRESOLVED_REFERENCES", [])


@pytest.mark.parametrize(
    ("text", "outcome", "detail"),
    [
        ("name: value\n", "NOT_OPENAPI", "no top-level `openapi`"),
        ("", "NOT_OPENAPI", "no top-level `openapi`"),
        ('swagger: "2.0"\npaths: {}\n', "UNSUPPORTED_VERSION", "'2.0'"),
        ("openapi: 3.2.0\npaths: {}\n", "UNSUPPORTED_VERSION", "'3.2.0'"),
        ("openapi: 3.1.0\nopenapi: 3.1.0\n", "MALFORMED_INPUT", "Duplicate key 'openapi'"),
        ("openapi: [3.1.0\n", "MALFORMED_INPUT", "expected"),
        ("openapi: 3.1.0\npaths: &a\n  /x: *a\n", "MALFORMED_INPUT", "alias contains itself"),
        ("openapi: 3.1.0\npaths: []\n", "MALFORMED_INPUT", "#/paths must be a mapping"),
        (
            "openapi: 3.1.0\ncomponents: {schemas: {A: {type: int}}}\n",
            "MALFORMED_INPUT",
            "names no JSON Schema type",
        ),
        (
            "openapi: 3.0.3\ncomponents: {schemas: {A: {type: object, required: true}}}\n",
            "MALFORMED_INPUT",
            "required must be a list",
        ),
    ],
)
def test_unusable_document(run: Run, text: str, outcome: str, detail: str) -> None:
    report = run(text)
    assert report["type"] == outcome
    assert detail in report["problems"][0]["detail"]


def test_empty_contract_is_not_clean(run: Run) -> None:
    assert run("openapi: 3.1.0\npaths: {}\n")["type"] == "EMPTY_CONTRACT"


def test_unreadable_file_and_wrong_arguments(run: Run, tmp_path: Path) -> None:
    binary = tmp_path / "binary.yaml"
    _ = binary.write_bytes(b"\xff\xfe\x00")
    assert run.path(tmp_path / "absent.yaml")["type"] == "UNREADABLE_INPUT"
    assert run.path(binary)["type"] == "UNREADABLE_INPUT"
    assert run.path()["type"] == "INVALID_ARGUMENTS"


def test_json_document_with_tabs(run: Run) -> None:
    document = {
        "openapi": "3.0.3",
        "components": {"schemas": {"Name": {"type": "string", "maxLength": 9}}},
    }
    text = json.dumps(document, indent="\t")
    assert run(text, name="api.json")["type"] == "CLEAN"
    report = run(text.replace("maxLength", "title"), name="api.json")
    assert [(item["rule"], item["line"]) for item in report["findings"]] == [
        ("UNCONSTRAINED_STRING", 5)
    ]
    repeated = text.replace('"title"', '"type"').replace('"maxLength": 9', '"type": "string"')
    assert run(repeated, name="api.json")["type"] == "MALFORMED_INPUT"


def test_yaml_merge_key_adds_fields(run: Run) -> None:
    text = "openapi: 3.1.0\nx-id: &id {type: string}\ncomponents: {schemas: {A: {<<: *id%s}}}\n"
    assert found(run(text % "")) == {("UNCONSTRAINED_STRING", f"{SCHEMAS}/A")}
    assert run(text % ", maxLength: 9")["type"] == "CLEAN"


def acceptance(rule: str, pointer: str, reason: str) -> str:
    return json.dumps([{"rule": rule, "pointer": pointer, "reason": reason}])


@pytest.fixture
def accept(run: Run, tmp_path: Path) -> Callable[[str, str], Report]:
    def call(document: str, acceptances: str) -> Report:
        path = tmp_path / "accepted.yaml"
        _ = path.write_text(acceptances, encoding="utf-8")
        return run(document, "--accept", str(path))

    return call


OPEN_BANK = f"{SCHEMAS}/BankPaymentMethod"


def test_acceptance_covers_only_its_finding(accept: Callable[[str, str], Report]) -> None:
    document = mutate(VARIANTS, CLOSED_BANK)
    accepted = acceptance("OPEN_OBJECT", OPEN_BANK, "Partners add fields.")
    report = accept(document, accepted)
    assert report["type"] == "CLEAN"
    assert [(item["pointer"], item["reason"]) for item in report["accepted"]] == [
        (OPEN_BANK, "Partners add fields.")
    ]
    second = mutate(VARIANTS, CLOSED_BANK, (CARD_VALUE, "          minLength: 1\n"))
    assert found(accept(second, accepted)) == {
        ("DISCRIMINATOR_VALUE_OPEN", f"{SCHEMAS}/PaymentMethod/oneOf/0")
    }


def test_unused_acceptance_is_a_finding(accept: Callable[[str, str], Report]) -> None:
    accepted = acceptance("OPEN_OBJECT", OPEN_BANK, "Partners add fields.")
    report = accept(mutate(VARIANTS), accepted)
    assert report["type"] == "FINDINGS"
    assert found(report) == {("UNUSED_ACCEPTANCE", OPEN_BANK)}


@pytest.mark.parametrize(
    "content",
    [
        acceptance("OPEN_OBJECT", OPEN_BANK, "  "),
        acceptance("OPEN_OBJECTS", OPEN_BANK, "Partners add fields."),
        json.dumps([{"rule": "OPEN_OBJECT", "reason": "Partners add fields."}]),
        "rule: OPEN_OBJECT\n",
    ],
)
def test_unclear_acceptance_is_rejected(accept: Callable[[str, str], Report], content: str) -> None:
    assert accept(mutate(VARIANTS, CLOSED_BANK), content)["type"] == "INVALID_ACCEPTANCE"


def test_locked_command_reads_a_bundled_example(tmp_path: Path) -> None:
    result = subprocess.run(
        ["uv", "run", "--locked", "--script", SCRIPT, VARIANTS],
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
    )
    assert (result.returncode, json.loads(result.stdout)["type"]) == (0, "CLEAN")
