# Python proof boundaries

Use frozen, slotted dataclasses for immutable records, Enum or Literal for finite
vocabulary, unions for case-specific outcomes, Protocol for explicit capabilities,
and `assert_never` for exhaustive elimination. A NewType separates identities
statically but does not validate a value. Parse unknown JSON through `object`
and structured shape checks; never pass Any into the core. Annotate each use of
`object` outside a parser with the reason a narrower type cannot apply.
Make parameters that share a type keyword-only, so callers cannot swap them.

A private implementation and public parser narrow construction authority; Python
privacy is a checked convention, not an unforgeable capability. Keep mutation,
reflection, deserialization, and foreign code outside the trusted core. A frozen
dataclass does not freeze nested mutable containers. Prefer tuples and immutable
members. Test constructors and parsers at runtime where static proof ends.

Domain failures are union cases, not exceptions. Name each failure as its own
frozen dataclass and close the set with a `type` alias; do not test membership
through a shared base class, which admits any future subclass. A documented
OSError at a file adapter can become Unreadable; a parser returns InvalidInput.
Do not catch Exception to hide a broken invariant. Programmer defects remain
defects and must terminate verification. Preserve KeyboardInterrupt and cancellation.
Closure purity is enforced through explicit signatures, review, and tests that
forbid capability calls on rejected paths; Python cannot prove it statically.
Wire adapters to the core in one composition root, usually `main`.
Pass every argument to a subprocess as a list element, never through a shell.

A JSON value that parses can still fail when the program writes it. On CPython
3.12.3 on Linux x86-64, `json.loads` accepts lists nested 9,997 deep and raises
`RecursionError` above that. `json.dumps` with `indent` raises it near the
interpreter's recursion limit, 1,000 by default: a list nested 2,000 deep parses,
then fails with `indent=2`, yet succeeds without `indent`. `json.dump` has the
lower limit even without `indent`. Other versions and platforms differ. Bound the
depth where you parse, without recursion, above the depth of real data and far
below the recursion limit:

```python
MAX_DEPTH = 100


@dataclass(frozen=True, slots=True)
class Parsed:
    value: object  # The shape is unknown until the caller's shape checks.


@dataclass(frozen=True, slots=True)
class InvalidInput:
    """The bytes are not JSON that Python can parse."""


@dataclass(frozen=True, slots=True)
class TooDeep:
    """The value nests beyond MAX_DEPTH."""


type JsonRead = Parsed | InvalidInput | TooDeep


def is_container(value: object) -> TypeGuard[dict[str, object] | list[object]]:
    return isinstance(value, (dict, list))


def children(container: dict[str, object] | list[object]) -> list[object]:
    match container:
        case dict():
            return list(container.values())
        case list():
            return container
    assert_never(container)


def read_json(raw: bytes) -> JsonRead:
    try:
        value: object = json.loads(raw)
    except ValueError:
        return InvalidInput()
    except RecursionError:
        return TooDeep()
    level: list[object] = [value]
    for _ in range(MAX_DEPTH + 1):
        containers = [item for item in level if is_container(item)]
        if not containers:
            return Parsed(value)
        level = [child for item in containers for child in children(item)]
    return TooDeep()
```

Catch `ValueError` here: `JSONDecodeError` is only one of its cases. Most invalid
UTF-8 in `bytes` raises `UnicodeDecodeError`, and an integer with more digits than
`sys.get_int_max_str_digits()`, 4,300 by default, raises a plain `ValueError`.
`RecursionError` is a `RuntimeError`, so it needs its own clause.

Before you narrow a wide `except` clause, list each error that it converts and the
step that raises it. Keep one test input for each raising step. An input that fails
in the first step proves nothing about later steps: a list nested 200,000 deep
fails in `json.loads`, so only a shallower one, such as 2,000, reaches the encoder
when nothing bounds the depth.

Tests should cover boundaries and laws: valid and invalid values, each failure,
exhaustive mapping, retained failure identity, and no effect after rejection.
Replace a capability with a small typed fake that records its calls and holds
state. Do not use mocks, monkeypatching, or sleeps; inject time and randomness.
Watch each new test fail before the change that makes it pass.
The repository keeps a negative type fixture that must fail for the intended
checker error. A process failure or missing import is not a successful negative check.
For changed domain logic in a project layout, read
[mutation testing](mutation-testing.md) before claiming the tests are sufficient.
