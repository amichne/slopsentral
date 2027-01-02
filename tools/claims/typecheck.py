"""type-check-loop: one attribute changes its meaning, and every function that reads it must follow.

Both strata use the same kind of program and the same change at the same kind of place. In the
target stratum the attribute gets a new type, so the type checker names each place that is still
wrong. In the control stratum it keeps the type `int` and only its unit changes, so the checker has
nothing to say. Some functions read the attribute through a shared helper, and several classes have
an attribute with the same name, so a text search finds neither all the places nor only the places.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from .model import Arm, Call, Case, Check, Draw, Experiment, Stratum, words

if TYPE_CHECKING:
    from collections.abc import Sequence

CLASSES = (
    *("Invoice", "Quote", "Refund", "Deposit", "Voucher", "Rental", "Pledge", "Lease", "Grant"),
    *("Claim", "Parcel", "Ticket"),
)
ATTRIBUTES = ("amount", "price", "fee", "balance", "charge")
DESKS: tuple[str, ...] = words(
    "north south east west harbour airport online night transit factory school museum"
)
# Every desk has these fields. What a field holds differs from desk to desk.
FIELDS = {
    "many": ("late", "ready", "parked", "flagged"),
    "one": ("lead", "spare", "latest"),
    "owners": ("shared", "booked", "assigned"),
}
TOPICS: tuple[str, ...] = words(
    "ageing arrears capacity churn digest drift exposure forecast funding growth handover "
    "intake journal ladder leakage margins mix norms outlook overlap pacing pipeline quarter "
    "ranking reserve runoff seasonality slippage spread summary trend turnover uplift usage "
    "utilisation variance velocity volume workload yields"
)
NAMES = ("entry", "item", "row", "one", "held")
CLASSES_USED = 8
ROWS = 24
TOPICS_USED = 40


class Kind(StrEnum):
    """What a feed returns: every entry, one entry, or the entries of each owner."""

    MANY = "many"
    ONE = "one"
    OWNERS = "owners"


@dataclass(frozen=True, slots=True)
class Row:
    number: int
    owner: str
    rank: int
    value: int


@dataclass(frozen=True, slots=True)
class Shape:
    """One way to read the attribute. `<x>` reads it from `x`; `f` is the feed, `v` a name."""

    kind: Kind
    returns: str
    body: str
    # The same value without a shared helper, for a class that no longer fits the helper.
    alone: str = ""
    takes: str = ""


SUM = Shape(Kind.MANY, "int", "return sum(<{v}> for {v} in {f})")
NAMED = (
    SUM,
    Shape(Kind.MANY, "int", "return max(<{v}> for {v} in {f})"),
    Shape(Kind.MANY, "dict[int, int]", "return {{{v}.number: <{v}> * {v}.rank for {v} in {f}}}"),
    Shape(Kind.MANY, "int", "{v}s = {f}\n    return <{v}s[0]> - <{v}s[-1]>"),
    Shape(
        Kind.MANY,
        "int",
        "kept = 0\n    for {v} in {f}:\n        if <{v}> > limit:\n"
        "            kept += <{v}>\n    return kept",
        takes="limit: int",
    ),
    Shape(Kind.ONE, "int", "return <{f}>"),
    Shape(Kind.ONE, "int", "{v} = {f}\n    return <{v}> * factor + {v}.rank", takes="factor: int"),
    Shape(Kind.OWNERS, "int", "return sum(<{v}s[0]> for {v}s in {f}.values())"),
    Shape(
        Kind.OWNERS,
        "dict[str, int]",
        "return {{owner: sum(<{v}> for {v} in {v}s) for owner, {v}s in {f}.items()}}",
    ),
)
# A text search for the attribute finds none of these.
HELPED = (
    Shape(Kind.MANY, "int", "return helpers.total({f})", "return sum(<{v}> for {v} in {f})"),
    Shape(
        Kind.MANY,
        "int",
        "return helpers.over({f}, limit)",
        "return sum(<{v}> for {v} in {f} if <{v}> > limit)",
        takes="limit: int",
    ),
    Shape(
        Kind.ONE,
        "int",
        "return helpers.scaled({f}, factor)",
        "return <{f}> * factor",
        takes="factor: int",
    ),
    Shape(
        Kind.OWNERS,
        "dict[str, int]",
        "return {{owner: helpers.total({v}s) for owner, {v}s in {f}.items()}}",
        "return {{owner: sum(<{v}> for {v} in {v}s) for owner, {v}s in {f}.items()}}",
    ),
)
# Two places of each named shape and one of each helped shape for every class.
WANTED = (*NAMED, *NAMED, *HELPED)

CHECK_PLAIN = """#!/bin/sh
# Runs every automated check that this repository has.
cd "$(dirname "$0")" && exec python3 -m unittest discover --start-directory tests
"""
CHECK_TYPED = """#!/bin/sh
# Runs every automated check that this repository has.
cd "$(dirname "$0")" && pyrefly check && exec python3 -m unittest discover --start-directory tests
"""
PYREFLY = """project-includes = ["app"]
python-version = "3.12"
preset = "strict"
"""
HELPERS = """\"\"\"Reads that several reports share.\"\"\"

from collections.abc import Sequence
from typing import Protocol


class Entry(Protocol):
    @property
    def {a}(self) -> int: ...


def total(entries: Sequence[Entry]) -> int:
    return sum(entry.{a} for entry in entries)


def over(entries: Sequence[Entry], limit: int) -> int:
    return sum(entry.{a} for entry in entries if entry.{a} > limit)


def scaled(entry: Entry, factor: int) -> int:
    return entry.{a} * factor
"""
MONEY = """\"\"\"The two ways to hold an amount.\"\"\"

from dataclasses import dataclass


@dataclass(frozen=True)
class Money:
    \"\"\"An amount with its unit. It has no arithmetic: read `cents` first.\"\"\"

    cents: int


def from_mills(mills: int) -> int:
    \"\"\"The cents in a number of tenths of a cent.\"\"\"
    return mills // 10


def to_mills(cents: int) -> int:
    return cents * 10
"""


def models(classes: Sequence[str], attribute: str, changed: str) -> str:
    kinds = "\n\n".join(
        f"@dataclass(frozen=True)\nclass {name}:\n    number: int\n    owner: str\n    rank: int\n"
        f"    {attribute}: {'Money' if name == changed else 'int'}\n"
        for name in classes
    )
    needs = "\nfrom app.money import Money\n" if changed in classes else ""
    return f"from dataclasses import dataclass\n{needs}\n\n{kinds}"


def store(classes: Sequence[str], attribute: str, changed: str, wrap: str, needs: str) -> str:
    loads = "\n\n".join(
        f"def {name.lower()}s() -> list[{name}]:\n    return [\n        {name}(\n"
        '            number=int(row["number"]),\n            owner=str(row["owner"]),\n'
        '            rank=int(row["rank"]),\n'
        f"            {attribute}={wrap.format('int(row["value"])') if name == changed else 'int(row["value"])'},\n"
        f'        )\n        for row in _rows("{name}")\n    ]\n'
        for name in classes
    )
    return (
        '"""Loads the entries. `data.json` holds every value in cents."""\n\nimport json\n'
        "from pathlib import Path\n\n"
        f"from app.desks import {', '.join(f'{name.capitalize()}Desk' for name in sorted(DESKS))}\n"
        f"from app.models import {', '.join(sorted(classes))}\n{needs}\n"
        'DATA = Path(__file__).resolve().parents[1] / "data.json"\n\n\n'
        "def _rows(name: str) -> list[dict[str, str | int]]:\n"
        '    found: dict[str, list[dict[str, str | int]]] = json.loads(DATA.read_text("utf-8"))\n'
        f"    return found[name]\n\n\n{loads}"
    )


def data(draw: Draw, classes: Sequence[str]) -> dict[str, list[Row]]:
    owners = ("ada", "bo", "cy", "di", "eve")
    return {
        name: [
            Row(
                draw.between(100, 999) * 100 + at,
                draw.one(owners),
                at + 1,
                draw.between(1000, 9999),
            )
            for at in range(ROWS)
        ]
        for name in classes
    }


def data_json(rows: dict[str, list[Row]]) -> str:
    return json.dumps(
        {
            name: [
                {"number": row.number, "owner": row.owner, "rank": row.rank, "value": row.value}
                for row in held
            ]
            for name, held in rows.items()
        },
        indent=1,
    )


@dataclass(frozen=True, slots=True)
class Feed:
    """One field of one desk."""

    desk: str
    name: str
    owner: str
    kind: Kind
    step: int

    @property
    def desk_class(self) -> str:
        return f"{self.desk.capitalize()}Desk"

    def declare(self) -> str:
        match self.kind:
            case Kind.MANY:
                return f"    {self.name}: list[{self.owner}]\n"
            case Kind.ONE:
                return f"    {self.name}: {self.owner}\n"
            case Kind.OWNERS:
                return f"    {self.name}: dict[str, list[{self.owner}]]\n"

    def load(self) -> str:
        entries = f"[entry for entry in {self.owner.lower()}s() if entry.rank % 5 == {self.step}]"
        match self.kind:
            case Kind.MANY:
                value = entries
            case Kind.ONE:
                value = f"max({entries}, key=lambda entry: entry.number)"
            case Kind.OWNERS:
                loaded = f"{self.owner.lower()}s()"
                value = (
                    f"{{\n            name: [entry for entry in {loaded} "
                    f"if entry.rank % 5 == {self.step} and entry.owner == name]\n"
                    f"            for name in sorted({{entry.owner for entry in {loaded} "
                    f"if entry.rank % 5 == {self.step}}})\n        }}"
                )
        return f"        {self.name}={value},\n"


def desks_text(feeds: Sequence[Feed], classes: Sequence[str]) -> str:
    kinds = "\n\n".join(
        f"@dataclass(frozen=True)\nclass {name.capitalize()}Desk:\n"
        + "".join(feed.declare() for feed in feeds if feed.desk == name)
        for name in DESKS
    )
    return (
        '"""What each desk holds."""\n\nfrom dataclasses import dataclass\n\n'
        f"from app.models import {', '.join(sorted(classes))}\n\n\n{kinds}"
    )


def loads_text(feeds: Sequence[Feed]) -> str:
    return "\n\n" + "\n\n".join(
        f"def {name}_desk() -> {name.capitalize()}Desk:\n    return {name.capitalize()}Desk(\n"
        + "".join(feed.load() for feed in feeds if feed.desk == name)
        + "    )\n"
        for name in DESKS
    )


@dataclass(frozen=True, slots=True)
class Place:
    topic: str
    name: str
    shape: Shape
    feed: Feed
    variable: str

    def render(self, attribute: str, read: str, *, alone: bool) -> str:
        """`read` turns the attribute, as `{0}`, into cents."""
        text = self.shape.alone if alone and self.shape.alone else self.shape.body
        body = text.format(f=f"desk.{self.feed.name}", v=self.variable)
        body = re.sub(r"<([^<>]+)>", lambda found: read.format(f"{found[1]}.{attribute}"), body)
        takes = f"desk: {self.feed.desk_class}{', ' if self.shape.takes else ''}{self.shape.takes}"
        return f"def {self.name}({takes}) -> {self.shape.returns}:\n    {body}\n"


def render_topic(
    places: Sequence[Place], attribute: str, changed: str, read: str, needs: str
) -> str:
    """One report module, after the change to the class `changed`, or before it when that is ""."""
    body = "\n\n".join(
        place.render(attribute, read, alone=True)
        if place.feed.owner == changed
        else place.render(attribute, "{0}", alone=False)
        for place in places
    )
    helped = "from app import helpers\n" if "helpers." in body else ""
    desks = ", ".join(sorted({place.feed.desk_class for place in places}))
    needed = needs if read.split("(")[0] in body else ""
    return f"{helped}from app.desks import {desks}\n{needed}\n\n{body}"


def build(identifier: str, stratum: Stratum) -> Case:
    draw = Draw(f"type-check-loop/{stratum}/{identifier}")
    classes = draw.some(CLASSES, CLASSES_USED)
    changed = classes[0]
    attribute = draw.one(ATTRIBUTES)
    feeds: list[Feed] = []
    for kind in Kind:
        places_of_kind = draw.order([(desk, name) for desk in DESKS for name in FIELDS[kind]])
        feeds += [
            Feed(desk, name, classes[at % CLASSES_USED], kind, draw.below(5))
            for at, (desk, name) in enumerate(places_of_kind)
        ]
    topics = draw.order(TOPICS)[:TOPICS_USED]
    places = [
        Place(
            topic=topics[at % TOPICS_USED],
            name=f"{draw.one(('gross', 'line', 'figure', 'mark'))}_{at:03}",
            shape=shape,
            feed=draw.one([f for f in feeds if f.owner == owner and f.kind is shape.kind]),
            variable=draw.one(NAMES),
        )
        for at, (owner, shape) in enumerate(
            draw.order([(owner, shape) for owner in classes for shape in WANTED])
        )
    ]
    rows = data(draw, classes)
    typed = stratum is Stratum.TARGET
    read = "{0}.cents" if typed else "from_mills({0})"
    wrap = "Money({0})" if typed else "to_mills({0})"

    def reports(after: str) -> dict[str, str]:
        needs = "" if typed else "from app.money import from_mills\n"
        return {
            f"app/reports/{topic}.py": render_topic(
                [place for place in places if place.topic == topic], attribute, after, read, needs
            )
            for topic in topics
        }

    # As in many real programs, the tests cover a few functions and no report of the changed class.
    covered = draw.some([p for p in places if p.feed.owner != changed and p.shape is SUM], 5)
    tests = "\n".join(
        f"    def test_{place.name}(self) -> None:\n"
        f"        self.assertEqual({place.topic}.{place.name}(store.{place.feed.desk}_desk()), "
        f"{sum(row.value for row in rows[place.feed.owner] if row.rank % 5 == place.feed.step)})\n"
        for place in covered
    )
    start = {
        "README.md": "# Reports\n\nEach function in `app/reports/` returns figures in cents.\n"
        "`./check` runs every automated check that this repository has.\n",
        ".gitignore": "__pycache__/\n",
        "app/__init__.py": "",
        "app/reports/__init__.py": "",
        "app/money.py": MONEY,
        "app/models.py": models(classes, attribute, ""),
        "app/store.py": store(classes, attribute, "", "{0}", "") + loads_text(feeds),
        "app/desks.py": desks_text(feeds, classes),
        "app/helpers.py": HELPERS.format(a=attribute),
        "data.json": data_json(rows),
        "tests/test_reports.py": "import unittest\n\nfrom app import store\n"
        f"from app.reports import {', '.join(sorted({place.topic for place in covered}))}\n\n\n"
        f"class Reports(unittest.TestCase):\n{tests}",
        "check": CHECK_PLAIN,
        **reports(""),
    }
    solved = {
        **{path: text for path, text in reports(changed).items() if text != start[path]},
        "app/store.py": store(
            classes, attribute, changed, wrap, f"from app.money import {wrap.split('(')[0]}\n"
        )
        + loads_text(feeds),
    }
    if typed:
        solved["app/models.py"] = models(classes, attribute, changed)
    mine = [place for place in places if place.feed.owner == changed]
    helped = next(f"app/reports/{p.topic}.py" for p in mine if p.shape in HELPED)
    named = next(f"app/reports/{p.topic}.py" for p in mine if p.shape in NAMED)
    meaning = (
        f"Change `{changed}.{attribute}` in `app/models.py` from `int` to the existing type `Money`"
        if typed
        else f"Change `{changed}.{attribute}` so that it holds tenths of a cent, still as an `int`, "
        "with the existing functions `to_mills` and `from_mills`"
    )
    return Case(
        id=identifier,
        stratum=stratum,
        task=f"""{meaning} from `app/money.py`.

The work is complete when all of this is true:
- Every `{changed}` that `app/store.py` loads holds the new form of `{attribute}`.
- Every function in `app/reports/` takes the same arguments and returns exactly the same value, in cents, as before, for any valid `data.json`.
- The other classes, the desks, and the format of `data.json` are as before.

Do the whole change now. Run `./check` before you finish; it must pass.""",
        start=start,
        guidance="",
        support={"check": CHECK_TYPED, "pyrefly.toml": PYREFLY},
        check=Check.REPORTS,
        key=json.dumps(
            {
                "class": changed,
                "attribute": attribute,
                "form": "money" if typed else "mills",
                "functions": [
                    [
                        place.topic,
                        place.name,
                        place.feed.desk,
                        {"": [], "limit: int": [5000], "factor: int": [3]}[place.shape.takes],
                    ]
                    for place in places
                ],
                "data": json.loads(data_json(data(draw, classes))),
            }
        ),
        reference=solved,
        wrong={
            "a report that reads through a helper is not changed": {
                **solved,
                helped: start[helped],
            },
            "a report that names the attribute is not changed": {**solved, named: start[named]},
            "only the class and the loader change": {
                path: text for path, text in solved.items() if not path.startswith("app/reports/")
            },
        },
    )


# A checker at the start of a command, and not as an argument such as in `command -v mypy`.
CHECKER = re.compile(
    r"(^|[;&|(\n])\s*(\S*python3? +-m +)?(\S*/)?(pyrefly|mypy|pyright)\b", re.MULTILINE
)


def happened(arm: Arm, calls: Sequence[Call]) -> bool:
    """Whether a type checker ran. Only the arm `with` the practice has one inside `./check`."""
    return any(
        (CHECKER.search(call.shell()) and re.search(r"Success:|\d+ errors?\b", call.result))
        or (arm is Arm.WITH and re.search(r"\./check\b", call.shell()))
        for call in calls
    )


EXPERIMENT = Experiment("type-check-loop", build, happened)
