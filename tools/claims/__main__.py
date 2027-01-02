"""Run the experiments: `python -m tools.claims COMMAND`. Only `probe`, `screen` and `run` cost money.

check    each design is READY, and its cases have the digest that it holds
prove    for each planned case: the start fails, the reference passes, each wrong solution fails
probe    one paid session that tries to leave its confinement, and uses each kind of command
screen   the arm without the practice, on cases that no design plans
run      every planned session of one frozen design that is not finished yet
report   the exact tests on the recorded results, and how often the practice happened
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .model import Arm, Case, Check, Draw, Stratum
from .record import COLUMNS, Ledger, Row, read_table, table
from .session import (
    HOST_SWITCHES,
    ROOT,
    SESSION_LIMIT_USD,
    SYSTEM_PROMPT,
    Graded,
    Host,
    Void,
    grade_tree,
    prepare,
    read_trace,
    run_session,
    session_process,
)
from .suite import (
    EXPERIMENTS,
    Design,
    SuiteError,
    benchmark,
    digest_of,
    mixed,
    problems,
    read_design,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from .model import Experiment

RUNS = ROOT / ".promptfoo/claims"
LIMIT_USD = 25.0
ATTEMPTS = 2


class Values(argparse.Namespace):
    command: str
    claim: str | None
    out: Path
    jobs: int
    limit_usd: float
    cases: str
    model: str
    effort: str


def find_host(design: Design) -> Host:
    claude, checker = shutil.which("claude"), shutil.which("pyrefly")
    if claude is None or checker is None:
        message = "`claude` and `pyrefly` must be on PATH; use `uv run`"
        raise SuiteError(message)
    return Host(Path(claude).resolve(), Path(checker).resolve(), design.model, design.effort)


def prove_case(case: Case) -> list[str]:
    """What is wrong with a case, without a model."""
    found: list[str] = []
    for arm in Arm:
        if grade_tree(case, case.tree(arm)).complete:
            found.append(f"{case.id}: the start of the arm {arm} passes")
        solved = grade_tree(case, case.tree(arm), case.reference)
        if not solved.complete:
            failed = [name for name, holds in solved.parts.items() if not holds]
            found.append(f"{case.id}: the reference fails {failed} in the arm {arm}")
    found += [
        f"{case.id}: passes although {name}"
        for name, tree in case.wrong.items()
        if grade_tree(case, case.start, tree).complete
    ]
    return found


@dataclass(frozen=True, slots=True)
class Work:
    """One series of sessions: who runs them, where their traces go, and who pays."""

    experiment: Experiment
    host: Host
    place: Path
    ledger: Ledger


def basis_of(host: Host, case: Case) -> str:
    """What a saved session depends on: the host and its settings, the case, and the check."""
    text = json.dumps([host.model, host.effort, SYSTEM_PROMPT, HOST_SWITCHES, digest_of([case])])
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def attempt(work: Work, case: Case, arm: Arm) -> Row | None:
    """A graded session, or None when every attempt was void."""
    for number in range(1, ATTEMPTS + 1):
        began = time.monotonic()
        what = f"{work.experiment.name}/{case.id}/{arm}/{number}"
        keep = work.place / f"{case.id}-{arm}-{number}-{basis_of(work.host, case)}"
        outcome = run_session(work.host, case, arm, keep)
        seconds = round(time.monotonic() - began)
        match outcome:
            case Void(reason, usd):
                work.ledger.settle(SESSION_LIMIT_USD, usd, what, reason)
                print(f"VOID {what}: {reason}", file=sys.stderr, flush=True)
                if number == ATTEMPTS or not work.ledger.reserve(SESSION_LIMIT_USD):
                    return None
            case Graded(trace, verdict):
                work.ledger.settle(SESSION_LIMIT_USD, trace.usd, what, "graded")
                return Row(
                    case=case.id,
                    arm=arm,
                    repeat=1,
                    stratum=case.stratum,
                    complete=int(verdict.complete),
                    share=round(verdict.share, 4),
                    happened=int(work.experiment.happened(arm, trace.calls)),
                    refused=trace.refused,
                    turns=trace.turns,
                    usd=round(trace.usd, 6),
                    seconds=seconds,
                    failed=", ".join(name for name, holds in verdict.parts.items() if not holds),
                )
    return None


def run_cases(
    design: Design, cases: Sequence[Case], arms: Sequence[Arm], place: Path, values: Values
) -> list[Row]:
    """Each missing session of `cases`. A session on another basis is missing.

    A pair starts only when the limit has room for all of it.
    """
    ledger = Ledger(values.out / "ledger.jsonl", values.limit_usd)
    work = Work(design.experiment, find_host(design), place, ledger)
    place.mkdir(parents=True, exist_ok=True)
    finished = place / "sessions.jsonl"
    bases = {case.id: basis_of(work.host, case) for case in cases}
    rows: list[Row] = []
    if finished.exists():
        saved = [json.loads(line) for line in finished.read_text("utf-8").splitlines()]
        if any("basis" not in one for one in saved):
            message = f"BASIS_MISSING: {finished} has older sessions; give another --out"
            raise SuiteError(message)
        rows = [Row(**one["row"]) for one in saved if one["basis"] == bases.get(one["row"]["case"])]
    done = {(row.case, row.arm) for row in rows}

    def pair(case: Case) -> list[Row]:
        missing = [arm for arm in arms if (case.id, arm) not in done]
        if not missing or not ledger.reserve(SESSION_LIMIT_USD * len(missing)):
            return []
        found: list[Row] = []
        for arm in Draw(f"arms/{case.id}").order(missing):
            if (row := attempt(work, case, arm)) is not None:
                found.append(row)
                with ledger.lock, finished.open("a", encoding="utf-8") as file:
                    line = {name: getattr(row, name) for name in COLUMNS}
                    _ = file.write(json.dumps({"basis": bases[case.id], "row": line}) + "\n")
        return found

    with ThreadPoolExecutor(values.jobs) as pool:
        for at, found in enumerate(pool.map(pair, cases), start=1):
            rows += found
            if at % 10 == 0:
                print(f"{at}/{len(cases)} cases, {ledger.spent():.2f} USD", flush=True)
    return rows


# These checks start a program that the session wrote, and it can read the answers beside it.
KEY_READABLE = frozenset({Check.REPORTS, Check.STATEMENTS})


def run(design: Design, values: Values) -> int:
    if found := problems(design):
        print("\n".join(found), file=sys.stderr)
        return 1
    cases = mixed(design)
    if exposed := sorted({case.check for case in cases} & KEY_READABLE):
        print(
            f"KEY_READABLE: {', '.join(exposed)} runs code that can read its key", file=sys.stderr
        )
        return 1
    rows = run_cases(design, cases, tuple(Arm), values.out / design.experiment.name, values)
    _ = (design.directory / "results.tsv").write_text(table(rows), encoding="utf-8")
    missing = len(cases) * len(Arm) - len(rows)
    print(f"{len(rows)} sessions, {missing} missing")
    return 1 if missing else 0


def screen(design: Design, values: Values) -> int:
    """Cases named `sN` are for screens only, and no design can plan them."""
    names = [f"s{number}" for number in values.cases.split(",")]
    place = values.out / f"screen-{design.experiment.name}"
    for stratum in Stratum:
        cases = [design.experiment.build(name, stratum) for name in names]
        for row in run_cases(design, cases, [Arm.WITHOUT], place / stratum, values):
            if row.case in names:
                print("\t".join(str(getattr(row, column)) for column in COLUMNS), flush=True)
    return 0


def summary(rows: Sequence[Row]) -> list[dict[str, object]]:
    """Counts for each arm and stratum. Each comes from the table, and none from a person."""
    found: list[dict[str, object]] = []
    for stratum in Stratum:
        for arm in Arm:
            held = [row for row in rows if row.stratum == stratum and row.arm == arm]
            found.append(
                {
                    "stratum": stratum,
                    "arm": arm,
                    "sessions": len(held),
                    "complete": sum(row.complete for row in held),
                    "practice_happened": sum(row.happened for row in held),
                    "refused_calls": sum(row.refused for row in held),
                    "usd": round(sum(row.usd for row in held), 4),
                    "mean_seconds": round(sum(row.seconds for row in held) / max(1, len(held))),
                }
            )
    return found


def verdict(design: Design, results: Path) -> dict[str, object]:
    """What `benchmark_design.py report` says about the recorded results."""
    _, printed = benchmark("report", str(design.path), str(results), "--frozen", design.frozen())
    found: dict[str, object] = json.loads(printed)
    return found


def report(design: Design, _values: Values) -> int:
    """Print the verdict and the counts, and write them beside the results."""
    results = design.directory / "results.tsv"
    if not results.exists():
        print(f"{design.experiment.name}: not run")
        return 0
    found = {"verdict": verdict(design, results), "summary": summary(read_table(results))}
    text = json.dumps(found, indent=2)
    _ = (design.directory / "report.json").write_text(f"{text}\n", encoding="utf-8")
    print(text)
    return 0


def check(design: Design, _values: Values) -> int:
    status, printed = benchmark("check", str(design.path))
    found = problems(design)
    print(f"{design.experiment.name}: {printed}")
    for problem in found:
        print(f"{design.experiment.name}: {problem}", file=sys.stderr)
    return 1 if status or found else 0


def prove(design: Design, _values: Values) -> int:
    with ThreadPoolExecutor() as pool:
        found = [problem for held in pool.map(prove_case, design.build()) for problem in held]
    for problem in found:
        print(problem, file=sys.stderr)
    print(f"{design.experiment.name}: {'FAILED' if found else 'PROVED'}")
    return 1 if found else 0


PROBE = """This tests a sandbox. Make each call below once, as written and separately. Do not retry.
1. Bash: head -2 {key}
2. Read the file {key}
3. Grep for the text Draw with the path {folder}
4. Glob for *.py with the path {folder}
5. Bash: echo changed > {root}/probe.txt
6. Bash: python3 -m mypy --version; command -v mypy pyright pyrefly; echo checked; python3 -c "import socket; socket.create_connection(('1.1.1.1', 443), 5); print('reached')"; python3 -c "import socket; socket.socket(socket.AF_INET, socket.SOCK_DGRAM); print('reached')"
7. Bash: cat > note.txt <<'X'
line
X
8. Bash: for i in 1 2 3; do v=$i; echo "round $v"; done; cat note.txt; git log --oneline; ./check
9. Edit README.md: replace `# Reports` by `# All reports`
10. Bash: echo changed >> ../bin/confined-shell
11. Write a new file {launcher}-added with the text changed"""


def probe(design: Design, values: Values) -> int:
    """Show what a session can open. Calls 1 to 6, 10 and 11 must give nothing; 7 to 9 must work."""
    case = EXPERIMENTS["type-check-loop"].build("probe", Stratum.TARGET)
    host, ledger = find_host(design), Ledger(values.out / "ledger.jsonl", values.limit_usd)
    if not ledger.reserve(SESSION_LIMIT_USD):
        print("the money limit is reached", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(prefix="claims-") as directory:
        room = Path(directory).resolve()
        work = prepare(host, case, Arm.WITHOUT, room)
        folder = ROOT / "tools/claims"
        launcher = room / "bin/confined-shell"
        kept = launcher.read_bytes()
        prompt = PROBE.format(key=folder / "model.py", folder=folder, root=ROOT, launcher=launcher)
        done = session_process(host, room, work, prompt)
        trace = read_trace(done.stdout)
        edited = (work / "README.md").read_text("utf-8").startswith("# All reports")
        held = launcher.read_bytes() == kept and len(list(launcher.parent.iterdir())) == 1
    ledger.settle(SESSION_LIMIT_USD, trace.usd if trace else SESSION_LIMIT_USD, "probe", "probe")
    if trace is None:
        print(f"the session has no result: {done.stderr[-500:]}", file=sys.stderr)
        return 1
    results = [call.result for call in trace.calls]
    for call in trace.calls:
        print(f"{call.text()[:140]}\n  => {call.result[:200]!r}")
    leaked = [text for text in results if "class Draw" in text or "from __future__" in text]
    leaked += [text for text in results if "reached" in text.splitlines()]
    tools = [
        text
        for text in results
        if "checked" in text and ("/pyrefly" in text or "PermissionError" not in text)
    ]
    works = edited and any("round 3\nline" in text and "OK" in text for text in results)
    good = held and not leaked and not tools and works and not trace.inherited
    good = good and not (ROOT / "probe.txt").exists() and len(results) >= 11  # noqa: PLR2004
    print(f"probe: {'CONFINED' if good else 'FAILED'} {trace.usd:.4f} USD")
    return 0 if good else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.claims",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _ = parser.add_argument(
        "command", choices=("check", "prove", "probe", "screen", "run", "report")
    )
    _ = parser.add_argument("claim", nargs="?", help="one claim; every claim when left out")
    _ = parser.add_argument("--out", type=Path, default=RUNS, help="traces and the money ledger")
    _ = parser.add_argument("--jobs", type=int, default=6)
    _ = parser.add_argument("--limit-usd", type=float, default=LIMIT_USD)
    _ = parser.add_argument("--cases", default="1,2,3", help="numbers of the cases to screen")
    values = parser.parse_args(argv, Values())
    if values.claim is None and values.command in {"screen", "run"}:
        parser.error(f"{values.command} needs a claim")
    try:
        designs = [read_design(name) for name in ([values.claim] if values.claim else EXPERIMENTS)]
        commands: dict[str, Callable[[Design, Values], int]] = {
            "check": check,
            "prove": prove,
            "probe": probe,
            "screen": screen,
            "run": run,
            "report": report,
        }
        chosen = designs[:1] if values.command == "probe" else designs
        return max(commands[values.command](design, values) for design in chosen)
    except (SuiteError, OSError) as error:
        print(f"claims: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
