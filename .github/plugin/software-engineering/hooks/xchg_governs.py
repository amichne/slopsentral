# Written by tools/governs_matcher.py from src/xchg/governs.py of the pinned xchg.
"""The actions a skill governs, each with a pattern and an example that proves it.

A pattern is searched by Python, JavaScript, Go, and Pkl, so it may use only the syntax
that means the same in all of them. `PORTABLE` is that subset, and `LIMITS` bounds what a
pattern can cost an engine that backtracks. `schema/Ir.pkl` holds the same text and
numbers, and a test compares the two. xchg does not use such an engine: `Pattern` follows
every split of the text at once. Both types here reject at construction, so code that holds
a `GovernedAction` never checks it again.
"""

from __future__ import annotations

import re
from dataclasses import InitVar, dataclass, field
from enum import StrEnum
from functools import cached_property
from typing import TYPE_CHECKING, assert_never

from xchg_jsonvalue import Rejected, array, exact, member, obj, string, text

if TYPE_CHECKING:
    from collections.abc import Callable

    from xchg_jsonvalue import Json, JsonObject

_COUNT = r"(?:0|[1-9][0-9]{0,2})"
_CHAR = r"[ -#%-',\-/->@-Z_-z~]"
_ESCAPE = r"\\[\\^$.|?*+()\[\]{}/nrtdDwWsS]"
_MEMBER = r"(?:[ -%'-,.-Z_-{}]|&(?!&)|\|(?!\|)|~(?!~)|\\[\\^$.|?*+()\[\]{}/nrt-])"
_CLASS = rf"\[\^?(?:-?(?:\\[dDwWsS]|{_MEMBER}(?:-{_MEMBER})?)+-?|-)\]"
_ATOM = rf"(?:{_CHAR}|{_ESCAPE}|\.|{_CLASS})"
_REPEAT = rf"(?:[*+?]\??|\{{{_COUNT}(?:,{_COUNT}?)?\}}\??)?"
TOKEN = re.compile(rf"({_ATOM})({_REPEAT})|(\((?:\?:)?)|(\))(\?\??)?|(\|)|([$^]|\\b)")
"""One token: an atom and its repeat, an opening, a closing and its repeat, a bar, or an
assertion. A group takes no unbounded repeat, because a repeat inside another one, such as
`(a+)+$`, makes a backtracking engine try every split."""
PORTABLE = re.compile(rf"(?:\(\?i\))?(?:{TOKEN.pattern})*")
"""The tokens of the portable subset. `_parse` proves the rest: that groups close, and that
no range or count is reversed."""
UNBOUNDED = re.compile(rf"(?:[*+]|\{{{_COUNT},\}})\??")
VARIABLE = re.compile(rf"(?:\?|\{{({_COUNT}),(?!\1\}}){_COUNT}\}})\??")
LIMITS = {
    "unbounded repeats": 6,
    "other variable quantifiers": 6,
    "groups with alternatives": 4,
    "alternation bars": 12,
}
"""The most of each construct in one pattern. Each makes a backtracking engine try more
splits of one text. A fixed count such as `{3}` is free."""
LONGEST = 256
"""The most characters that a pattern or an example may have."""
PRINTABLE = re.compile("[ -~]*")
"""One line of printable ASCII, the text on which every engine gives the same answer."""


def cost(source: str) -> dict[str, int]:
    """How many of each construct in `LIMITS` a pattern of the portable subset has."""
    tokens = [token.groups() for token in TOKEN.finditer(source)]
    repeats = [repeat for token in tokens for repeat in (token[1], token[4]) if repeat]
    outline = "".join("(" if t[2] else ")" if t[3] else "|" if t[5] else "" for t in tokens)
    bars, plain = outline.count("|"), ""
    while plain != outline:
        plain, outline = outline, re.sub(r"\([^()|]*\)", "", outline)
    return {
        "unbounded repeats": sum(UNBOUNDED.fullmatch(repeat) is not None for repeat in repeats),
        "other variable quantifiers": sum(
            VARIABLE.fullmatch(repeat) is not None for repeat in repeats
        ),
        "groups with alternatives": outline.count("("),
        "alternation bars": bars,
    }


type _Codes = frozenset[int]
"""ASCII codes, and `_OTHER` for every other character: no portable syntax tells those apart."""
_OTHER = 128
_ALL: _Codes = frozenset(range(_OTHER + 1))


def _codes(characters: str) -> _Codes:
    return frozenset(map(ord, characters))


_DIGIT = _codes("0123456789")
_WORD = _DIGIT | _codes("ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz")
_SPACE = _codes(" \t\n\r\f\v")
_ANY = _ALL - _codes("\n")
"""What `.` means outside a class. Inside one it is a literal."""
_SETS: dict[str, _Codes] = {
    r"\d": _DIGIT,
    r"\D": _ALL - _DIGIT,
    r"\w": _WORD,
    r"\W": _ALL - _WORD,
    r"\s": _SPACE,
    r"\S": _ALL - _SPACE,
}
"""The escapes that name a set of characters, outside a class and inside one."""
_CONTROLS = {r"\n": "\n", r"\r": "\r", r"\t": "\t"}
_CLASS_ITEM = re.compile(rf"(\\[dDwWsS])|({_MEMBER})(?:-({_MEMBER}))?|-")
_BOUNDS = re.compile(rf"\{{({_COUNT})(,?)({_COUNT})?\}}")


class _Assertion(StrEnum):
    START = "^"
    END = "$"
    WORD_EDGE = r"\b"


@dataclass(frozen=True, slots=True)
class _Unit:
    """One character out of `codes`, from `low` to `high` times; None is no upper bound."""

    codes: _Codes
    low: int
    high: int | None


@dataclass(frozen=True, slots=True)
class _Group:
    branches: tuple[tuple[_Node, ...], ...]
    optional: bool


type _Node = _Assertion | _Unit | _Group


def _parse(source: str, malformed: Callable[[str], Rejected]) -> _Group:
    """The structure of a text that `PORTABLE` matches, as one group around all of it."""
    folded = source.startswith("(?i)")
    open_groups: list[list[list[_Node]]] = [[[]]]
    for token in TOKEN.finditer(source, len("(?i)") if folded else 0):
        atom, repeat, opening, closing, optional, bar, assertion = token.groups()
        if opening:
            open_groups.append([[]])
        elif bar:
            open_groups[-1].append([])
        elif closing:
            branches = open_groups.pop()
            if not open_groups:
                raise malformed("closes a group that it did not open")
            open_groups[-1][-1].append(_group(branches, optional=bool(optional)))
        elif assertion:
            open_groups[-1][-1].append(_Assertion(assertion))
        else:
            low, high = _bounds(repeat, malformed)
            open_groups[-1][-1].append(_Unit(_atom(atom, malformed, folded=folded), low, high))
    if len(open_groups) != 1:
        raise malformed("does not close a group")
    return _group(open_groups[0], optional=False)


def _group(branches: list[list[_Node]], *, optional: bool) -> _Group:
    return _Group(tuple(tuple(branch) for branch in branches), optional)


def _bounds(repeat: str, malformed: Callable[[str], Rejected]) -> tuple[int, int | None]:
    match repeat[:1]:
        case "":
            return 1, 1
        case "*":
            return 0, None
        case "+":
            return 1, None
        case "?":
            return 0, 1
        case _:
            count = _BOUNDS.match(repeat)
            assert count is not None  # noqa: S101 - `_REPEAT` has no other form.
            low = int(count[1])
            high = int(count[3]) if count[3] else None if count[2] else low
            if high is not None and high < low:
                raise malformed("has a reversed count")
            return low, high


def _atom(atom: str, malformed: Callable[[str], Rejected], *, folded: bool) -> _Codes:
    negated = atom.startswith("[^")
    codes = (
        _class(atom[2 if negated else 1 : -1], malformed)
        if atom.startswith("[")
        else _outside(atom)
    )
    if folded:
        codes |= {ord(chr(code).swapcase()) for code in codes if code < _OTHER}
    return _ALL - codes if negated else codes


def _outside(atom: str) -> _Codes:
    """The characters that one atom outside a class matches."""
    return _ANY if atom == "." else _SETS.get(atom) or frozenset({_literal(atom)})


def _literal(spelling: str) -> int:
    """The one character that a literal names. A class resolves its members and the ends of
    its ranges only here, so no member can take a meaning that it has outside a class."""
    return ord(_CONTROLS.get(spelling, spelling[-1]))


def _class(body: str, malformed: Callable[[str], Rejected]) -> _Codes:
    codes: _Codes = frozenset()
    for item in _CLASS_ITEM.finditer(body):
        shorthand, first, last = item.groups()
        if shorthand:
            codes |= _SETS[shorthand]
            continue
        low = _literal(first or "-")
        high = _literal(last) if last else low
        if high < low:
            raise malformed("has a reversed range")
        codes |= frozenset(range(low, high + 1))
    return codes


class _Subject:
    """A text as sets of positions. Bit `i` of a set is the place before character `i`."""

    def __init__(self, subject: str) -> None:
        self._codes = [min(ord(character), _OTHER) for character in subject]
        self.everywhere = (1 << (len(subject) + 1)) - 1
        self._end = 1 << len(subject)
        self._before_last_newline = self._end >> 1 if subject.endswith("\n") else 0

    def _holding(self, codes: _Codes) -> int:
        """The positions whose next character is one of `codes`."""
        return sum(1 << i for i, code in enumerate(self._codes) if code in codes)

    @cached_property
    def _word_edges(self) -> int:
        word = self._holding(_WORD)
        return word ^ (word << 1)

    def after(self, group: _Group, starts: int) -> int:
        """Every position where a match of `group` can end if it starts at one of `starts`."""
        ends = starts if group.optional else 0
        for branch in group.branches:
            reached = starts
            for node in branch:
                reached = self._after_node(node, reached)
            ends |= reached
        return ends

    def _after_node(self, node: _Node, starts: int) -> int:
        match node:
            case _Group():
                return self.after(node, starts)
            case _Unit():
                return self._after_unit(node, starts)
            case _Assertion.START:
                return starts & 1
            case _Assertion.END:
                return starts & (self._end | self._before_last_newline)
            case _Assertion.WORD_EDGE:
                return starts & self._word_edges
        assert_never(node)

    def _after_unit(self, unit: _Unit, starts: int) -> int:
        """Each step moves every position by one character, so a set empties within the text."""
        holding = self._holding(unit.codes)
        for _ in range(unit.low):
            if not starts:
                return 0
            starts = (starts & holding) << 1
        ends = new = starts
        left = unit.high if unit.high is None else unit.high - unit.low
        while new and left != 0:
            new = ((new & holding) << 1) & ~ends
            ends |= new
            left = None if left is None else left - 1
        return ends


class Action(StrEnum):
    """What an agent is about to do, and the text that a pattern is searched against."""

    EDIT = "EDIT"
    """Change a file; the text is its path."""
    COMMAND = "COMMAND"
    """Run a shell command; the text is the command."""


@dataclass(frozen=True, slots=True)
class Pattern:
    """A regular expression in the portable subset. `where` names its origin in a rejection."""

    source: str
    where: InitVar[str]
    _parsed: _Group = field(init=False, repr=False, compare=False)

    def __post_init__(self, where: str) -> None:
        _ = text(self.source, where)
        if len(self.source) > LONGEST:
            raise Rejected("INVALID_PATTERN", f"{where} is longer than {LONGEST} characters")
        if not PORTABLE.fullmatch(self.source):
            raise Rejected(
                "INVALID_PATTERN", f"{where} is {self.source!r}, not in the portable subset"
            )
        for construct, count in cost(self.source).items():
            if count > LIMITS[construct]:
                raise Rejected(
                    "INVALID_PATTERN",
                    f"{where} has {count} {construct}, more than {LIMITS[construct]}",
                )

        def malformed(reason: str) -> Rejected:
            return Rejected("INVALID_PATTERN", f"{where} is {self.source!r}, which {reason}")

        object.__setattr__(self, "_parsed", _parse(self.source, malformed))

    def found_in(self, subject: str) -> bool:
        """Search anywhere in the text; `\\d`, `\\w`, `\\s`, `\\b`, and case cover ASCII only.

        The answer is proven equal in the other engines only for one line of printable
        ASCII, `PRINTABLE`. `docs/evaluation.md` states what a hook does with other text.

        The time grows with the length of the pattern times the length of the text. All
        possible matches advance together as one set of positions, so there is no split to
        try again.
        """
        text = _Subject(subject)
        return text.after(self._parsed, text.everywhere) != 0


@dataclass(frozen=True, slots=True)
class GovernedAction:
    """An action that a skill governs, with one line of text that its pattern finds."""

    action: Action
    pattern: Pattern
    example: str
    where: InitVar[str]

    def __post_init__(self, where: str) -> None:
        _ = text(self.example, where + ".example")
        if len(self.example) > LONGEST:
            raise Rejected(
                "EXAMPLE_MISMATCH", f"{where}.example is longer than {LONGEST} characters"
            )
        if not PRINTABLE.fullmatch(self.example):
            raise Rejected(
                "EXAMPLE_MISMATCH", f"{where}.example is not one line of printable ASCII"
            )
        if not self.pattern.found_in(self.example):
            raise Rejected(
                "EXAMPLE_MISMATCH",
                f"{where}: {self.pattern.source!r} is not found in {self.example!r}",
            )


def decode(value: Json, where: str) -> tuple[GovernedAction, ...]:
    return tuple(_governed(item, f"{where}[{i}]") for i, item in enumerate(array(value, where)))


def _governed(value: Json, where: str) -> GovernedAction:
    raw = exact(obj(value, where), {"action", "pattern", "example"}, where)
    return GovernedAction(
        member(Action, raw.get("action"), where + ".action"),
        Pattern(string(raw.get("pattern"), where + ".pattern"), where + ".pattern"),
        string(raw.get("example"), where + ".example"),
        where,
    )


def encode(governs: tuple[GovernedAction, ...]) -> list[Json]:
    return [_governed_json(item) for item in governs]


def _governed_json(item: GovernedAction) -> JsonObject:
    return {"action": item.action.value, "pattern": item.pattern.source, "example": item.example}
