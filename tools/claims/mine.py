"""Probe the tasks of `mined.py`: `python -m tools.claims.mine prove|run`. Only `run` costs money.

A run uses the arm without the practice, and its counts say only whether a task can fail.
"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

from .__main__ import LIMIT_USD, RUNS, Work, attempt, find_host, prove_case
from .mined import CASES, TASKS, MissingHistory
from .model import Arm, Experiment
from .record import COLUMNS, Ledger
from .session import SESSION_LIMIT_USD
from .suite import read_design

if TYPE_CHECKING:
    from collections.abc import Sequence

EXPERIMENT = Experiment("mined", lambda name, _: CASES[name](), lambda _arm, _calls: False)
# The model and its effort, which every experiment of the suite shares.
SETTINGS = "type-check-loop"


class Values(argparse.Namespace):
    command: str
    tasks: str
    first: int
    repeats: int
    jobs: int
    limit_usd: float
    out: Path


def prove(names: Sequence[str]) -> int:
    found: list[str] = []
    skipped = False
    for name in names:
        try:
            wrong = prove_case(CASES[name]())
        except MissingHistory as error:
            print(f"{name}: SKIPPED: {error}")
            skipped = True
            continue
        found += wrong
        print(f"{name}: {'FAILED' if wrong else 'PROVED'}")
    print("\n".join(found), file=sys.stderr)
    return 1 if found or skipped else 0


def run(names: Sequence[str], values: Values) -> int:
    # Every case is built before the first session, so a missing checkout costs nothing.
    try:
        cases = {name: CASES[name]() for name in names}
    except MissingHistory as error:
        print(f"MISSING_HISTORY: {error}", file=sys.stderr)
        return 2
    ledger = Ledger(values.out / "ledger.jsonl", values.limit_usd)
    host = find_host(read_design(SETTINGS))

    def one(given: tuple[int, str]) -> bool:
        repeat, name = given
        if not ledger.reserve(SESSION_LIMIT_USD):
            return False
        work = Work(EXPERIMENT, host, values.out / f"mined/{repeat}", ledger)
        row = attempt(work, cases[name], Arm.WITHOUT)
        if row is not None:
            shown = [str(repeat if one == "repeat" else getattr(row, one)) for one in COLUMNS]
            with ledger.lock:
                print("\t".join(shown), flush=True)
        return row is not None

    planned = [
        (at, name) for at in range(values.first, values.first + values.repeats) for name in names
    ]
    with ThreadPoolExecutor(values.jobs) as pool:
        finished = list(pool.map(one, planned))
    print(f"{sum(finished)} of {len(planned)} sessions, {ledger.spent():.4f} USD", file=sys.stderr)
    return 0 if all(finished) else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.claims.mine", description=__doc__)
    _ = parser.add_argument("command", choices=("prove", "run"))
    _ = parser.add_argument("--tasks", default=",".join(TASKS))
    _ = parser.add_argument("--first", type=int, default=1, help="number of the first repeat")
    _ = parser.add_argument("--repeats", type=int, default=3)
    _ = parser.add_argument("--jobs", type=int, default=4)
    _ = parser.add_argument("--limit-usd", type=float, default=LIMIT_USD)
    _ = parser.add_argument("--out", type=Path, default=RUNS, help="traces and the money ledger")
    values = parser.parse_args(argv, Values())
    names = values.tasks.split(",")
    if unknown := [name for name in names if name not in CASES]:
        parser.error(f"unknown task {unknown[0]}: choose from {', '.join(CASES)}")
    return prove(names) if values.command == "prove" else run(names, values)


if __name__ == "__main__":
    raise SystemExit(main())
