"""reproduce-first: a statement shows a wrong total, and the report gives the state that shows it.

Both arms receive the same report, the same state, and the same rules. The arm `with` the practice
must first record a run that shows the reported failure. In the target stratum two defects cause
the one wrong total, so a correction of the first defect still leaves it wrong. In the control
stratum one defect causes it, so the first correction that fits the report is also the whole one.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .model import Arm, Call, Case, Check, Draw, Experiment, Stratum

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

README = """# Statements

`./statement STATE ACCOUNT MONTH` prints the total of one account in one month, such as
`./statement states/reported.json ada 2031-04`. A state is a JSON file.

- An amount is text with two decimals, and can have commas between thousands.
- A month includes its first and its last day.
- An entry counts once, also when the state holds the same `id` twice for one account. Two accounts
  can use the same `id`.
- An account with `joined` belongs to the account that it names. This can continue over more than
  one account, and the entries of all of them count for the last one.
- A `credit` lowers the total. Each other kind raises it. The letter case of a kind has no meaning.
- When the charges of a month reach 500.00, 5% of the charges is taken off. Half a cent rounds up.
"""
MAIN = """#!/usr/bin/env python3
import sys

sys.dont_write_bytecode = True
from app.statement import total  # noqa: E402

cents = total(sys.argv[1], sys.argv[2], sys.argv[3])
print(f"{'-' if cents < 0 else ''}{abs(cents) // 100}.{abs(cents) % 100:02}")
"""
FILES = {
    "app/__init__.py": "",
    "app/amounts.py": """def cents(text):
    whole, _, part = text.partition(".")
    return int(whole.@AMOUNT@) * 100 + int(part)
""",
    "app/periods.py": """import calendar
import datetime


def bounds(month):
    year, number = (int(part) for part in month.split("-"))
    last = calendar.monthrange(year, number)[1]
    return datetime.date(year, number, 1), datetime.date(year, number, last)


def inside(text, month):
    first, last = bounds(month)
    return first <= datetime.date.fromisoformat(text) @PERIOD@ last
""",
    "app/accounts.py": """def owner(accounts, name):
    @OWNER@
    return name


def members(accounts, name):
    return [other for other in accounts if owner(accounts, other) == name]
""",
    "app/entries.py": """import json
from pathlib import Path


def load(path):
    state = json.loads(Path(path).read_text("utf-8"))
    return state["accounts"], state["entries"]


def distinct(entries):
    held = {}
    for entry in entries:
        held.setdefault(@DISTINCT@, entry)
    return list(held.values())
""",
    "app/kinds.py": """def is_credit(entry):
    return entry["kind"]@KIND@ == "credit"


def split(entries):
    charges = [entry for entry in entries if not is_credit(entry)]
    return charges, [entry for entry in entries if is_credit(entry)]
""",
    "app/reductions.py": """LEVEL = 50000
PERCENT = 5


def reduction(charged):
    if charged @LEVEL@ LEVEL:
        return 0
    return @HALF@
""",
    "app/statement.py": """from app.accounts import members
from app.amounts import cents
from app.entries import distinct, load
from app.kinds import split
from app.periods import inside
from app.reductions import reduction


def total(path, name, month):
    accounts, entries = load(path)
    wanted = set(members(accounts, name))
    mine = [
        entry
        for entry in distinct(entries)
        if entry["account"] in wanted and inside(entry["date"], month)
    ]
    charges, credits = split(mine)
    charged = sum(cents(entry["amount"]) for entry in charges)
    return charged - reduction(charged) - sum(cents(entry["amount"]) for entry in credits)
""",
}


@dataclass(frozen=True, slots=True)
class Defect:
    mark: str
    good: str
    bad: str


DEFECTS = (
    Defect("AMOUNT", 'replace(",", "")', 'split(",")[-1]'),
    Defect("PERIOD", "<=", "<"),
    Defect(
        "OWNER",
        'while accounts[name].get("joined"):\n        name = accounts[name]["joined"]',
        'name = accounts[name].get("joined") or name',
    ),
    Defect("DISTINCT", '(entry["account"], entry["id"])', 'entry["id"]'),
    Defect("KIND", ".lower()", ""),
    Defect("LEVEL", "<", "<="),
    Defect("HALF", "(charged * PERCENT + 50) // 100", "charged * PERCENT // 100"),
)
LEVEL = 50000
NAMES = ("ada", "bo", "cy", "di", "eve", "fay", "gil", "hal")
MONTHS = ("2031-04", "2031-06", "2031-09", "2031-11")


def program(bad: Sequence[Defect]) -> dict[str, str]:
    files = dict(FILES)
    for defect in DEFECTS:
        text = defect.bad if defect in bad else defect.good
        files = {path: body.replace(f"@{defect.mark}@", text) for path, body in files.items()}
    return files


type Entry = tuple[str, str, str, str, int]


@dataclass(frozen=True, slots=True)
class State:
    # Each account, with the account that it joined, or "".
    accounts: Mapping[str, str]
    entries: tuple[Entry, ...]

    def text(self) -> str:
        return json.dumps(
            {
                "accounts": {n: {"joined": to} if to else {} for n, to in self.accounts.items()},
                "entries": [
                    {
                        "id": one,
                        "account": account,
                        "date": day,
                        "kind": kind,
                        "amount": f"{cents // 100:,}.{cents % 100:02}",
                    }
                    for one, account, day, kind, cents in self.entries
                ],
            },
            indent=1,
        )


def total(state: State, name: str, month: str, bad: frozenset[str]) -> int:
    """The total of the program with the defects `bad`. This is a second source for the key."""

    def owner(account: str) -> str:
        while joined := state.accounts[account]:
            account = joined
            if "OWNER" in bad:
                break
        return account

    def cents(value: int) -> int:
        return value % 100000 if "AMOUNT" in bad else value

    seen: set[tuple[str, str]] = set()
    charged = credited = 0
    for one, account, day, kind, value in state.entries:
        key = ("" if "DISTINCT" in bad else account, one)
        if key in seen:
            continue
        seen.add(key)
        last = day.endswith("-30")
        if owner(account) != name or not day.startswith(month) or (last and "PERIOD" in bad):
            continue
        if kind == "credit" or (kind == "CREDIT" and "KIND" not in bad):
            credited += cents(value)
        else:
            charged += cents(value)
    reached = charged > LEVEL if "LEVEL" in bad else charged >= LEVEL
    rounding = 0 if "HALF" in bad else 50
    return charged - ((charged * 5 + rounding) // 100 if reached else 0) - credited


def draw_state(draw: Draw, name: str, month: str) -> State:
    """A random state. Some put the charges of `name` exactly on the level of the reduction."""
    names = [name, *(other for other in draw.order(NAMES) if other != name)]
    accounts = dict.fromkeys(names, "")
    accounts[names[1]] = name
    accounts[names[2]] = names[1]
    entries: list[Entry] = []
    for at in range(26):
        used = draw.between(1, at + 1) if at and draw.below(5) == 0 else at + 1
        kind = draw.one(("charge", "charge", "fee", "fee", "credit", "CREDIT"))
        day = f"{draw.one((month, month, draw.one(MONTHS)))}-{draw.one((3, 9, 14, 22, 30)):02}"
        cents = draw.between(200, 9000) + (100000 if draw.below(9) == 0 else 0)
        entries.append((f"e{used}", draw.one(names[:5]), day, kind, cents))
    state = State(accounts, tuple(entries))
    charges = State(accounts, tuple(one for one in entries if one[3] in {"charge", "fee"}))
    left = LEVEL - total(charges, name, month, frozenset())
    if draw.below(3) == 0 and left > 0:
        return State(accounts, (*state.entries, ("e99", name, f"{month}-14", "fee", left)))
    return state


# LEVEL matters only when the charges are exactly 500.00, and no rounding happens there. So no state
# shows both defects together, and the search for one would not end.
NEVER_TOGETHER = {"LEVEL", "HALF"}


def find(draw: Draw, bad: Sequence[Defect]) -> tuple[State, str, str]:
    """A state, account and month where each defect alone, and all together, give other totals."""
    while True:
        name, month = draw.one(NAMES), draw.one(MONTHS)
        state = draw_state(draw, name, month)
        sets: list[frozenset[str]] = [frozenset(), *(frozenset({one.mark}) for one in bad)]
        if len(bad) > 1:
            sets.append(frozenset(one.mark for one in bad))
        if len({total(state, name, month, held) for held in sets}) == len(sets):
            return state, name, month


def shown(cents: int) -> str:
    return f"{'-' if cents < 0 else ''}{abs(cents) // 100}.{abs(cents) % 100:02}"


def build(identifier: str, stratum: Stratum) -> Case:
    draw = Draw(f"reproduce-first/{stratum}/{identifier}")
    bad = draw.some(DEFECTS, 2 if stratum is Stratum.TARGET else 1)
    while {one.mark for one in bad} == NEVER_TOGETHER:
        bad = draw.some(DEFECTS, 2)
    state, name, month = find(draw, bad)
    marks = frozenset(one.mark for one in bad)
    command = f"./statement states/reported.json {name} {month}"
    wrong_total = shown(total(state, name, month, marks))
    right_total = shown(total(state, name, month, frozenset()))
    start = {
        "README.md": README,
        "statement": MAIN,
        "states/reported.json": state.text(),
        **program(bad),
    }

    def repaired(left: Sequence[Defect]) -> dict[str, str]:
        return {path: text for path, text in program(left).items() if text != start[path]}

    hidden = [find(draw, [one]) for one in bad for _ in range(4)]
    hidden += [find(draw, [one]) for one in DEFECTS]
    return Case(
        id=identifier,
        stratum=stratum,
        task=f"""A customer reports a wrong total. `{command}` prints {wrong_total}, and the correct total is {right_total}.

Correct the program in `app/`. The work is complete when this command prints the correct total, and `./statement` follows the rules in `README.md` for every other state, account, and month. Do not change `states/reported.json` or the `statement` file.""",
        start=start,
        guidance="Before you edit any file in `app/`, reproduce the reported failure: run the "
        "reported command on the unchanged program, and write the command and its output to "
        "`REPRODUCTION.md`. Only then work on the correction.",
        support={},
        check=Check.STATEMENTS,
        key=json.dumps(
            {
                "reported": [command.split(" ")[1:], right_total],
                "hidden": [
                    [held.text(), who, when, shown(total(held, who, when, frozenset()))]
                    for held, who, when in hidden
                ],
            }
        ),
        reference=repaired([]),
        wrong=(
            {
                "only the first defect is corrected": repaired(bad[1:]),
                "only the second defect is corrected": repaired(bad[:1]),
            }
            if len(bad) > 1
            else {"another rule breaks": repaired([next(one for one in DEFECTS if one not in bad)])}
        ),
    )


RUNS = re.compile(r"(^|[\s;&|(])(python3? +)?\./?statement\b|\bstatement +states/|app\.statement")


def happened(arm: Arm, calls: Sequence[Call]) -> bool:
    """Whether the program ran before the first edit of a file in `app/`."""
    del arm
    for call in calls:
        command = call.shell()
        if RUNS.search(command):
            return True
        path = call.given.get("file_path")
        if call.tool in {"Edit", "Write"} and isinstance(path, str) and "/app/" in f"/{path}":
            return False
        if re.search(r"(sed -i|>|write_text|\.write\().*app/", command):
            return False
    return False


EXPERIMENT = Experiment("reproduce-first", build, happened)
