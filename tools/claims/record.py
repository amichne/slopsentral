"""What a run writes: one file for each session, a ledger of all money, and one table of results."""

from __future__ import annotations

import csv
import json
import threading
from dataclasses import asdict, dataclass, fields
from io import StringIO
from typing import TYPE_CHECKING

from .model import Arm, Stratum

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


@dataclass(frozen=True, slots=True)
class Row:
    """One graded session, as `results.tsv` holds it."""

    case: str
    arm: str
    repeat: int
    stratum: str
    complete: int
    share: float
    # Whether the practice happened, from the trace.
    happened: int
    refused: int
    turns: int
    usd: float
    seconds: int
    # The parts of the hidden check that do not hold.
    failed: str


# An empty last column would be white space at the end of a line.
NONE = "-"
COLUMNS: tuple[str, ...] = tuple(field.name for field in fields(Row))


def table(rows: Sequence[Row]) -> str:
    text = StringIO()
    writer = csv.writer(text, delimiter="\t", lineterminator="\n")
    _ = writer.writerow(COLUMNS)
    for row in sorted(rows, key=lambda one: (one.case, one.arm)):
        _ = writer.writerow((asdict(row) | {"failed": row.failed or NONE}).values())
    return text.getvalue()


def read_table(path: Path) -> list[Row]:
    with path.open(encoding="utf-8", newline="") as file:
        return [
            Row(
                case=held["case"],
                arm=Arm(held["arm"]),
                repeat=int(held["repeat"]),
                stratum=Stratum(held["stratum"]),
                complete=int(held["complete"]),
                share=float(held["share"]),
                happened=int(held["happened"]),
                refused=int(held["refused"]),
                turns=int(held["turns"]),
                usd=float(held["usd"]),
                seconds=int(held["seconds"]),
                failed="" if held["failed"] == NONE else held["failed"],
            )
            for held in csv.DictReader(file, delimiter="\t")
        ]


class Ledger:
    """Every paid session of every experiment in one file. It refuses work past the limit."""

    def __init__(self, path: Path, limit: float) -> None:
        self.path: Path = path
        self.limit: float = limit
        self.reserved: float = 0.0
        self.lock: threading.Lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)

    def spent(self) -> float:
        if not self.path.exists():
            return 0.0
        return sum(
            float(json.loads(line)["usd"]) for line in self.path.read_text("utf-8").splitlines()
        )

    def reserve(self, usd: float) -> bool:
        """Keep room for the highest cost of some sessions, or say that there is none."""
        with self.lock:
            if self.spent() + self.reserved + usd > self.limit:
                return False
            self.reserved += usd
            return True

    def settle(self, reserved: float, usd: float, what: str, outcome: str) -> None:
        with self.lock:
            self.reserved -= reserved
            with self.path.open("a", encoding="utf-8") as file:
                _ = file.write(json.dumps({"what": what, "usd": usd, "outcome": outcome}) + "\n")
