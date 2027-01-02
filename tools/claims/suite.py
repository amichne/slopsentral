"""The four experiments, their designs, and what a design must agree with before a run."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from . import plan, relations, reproduce, typecheck
from .model import Case, Check, Draw, Experiment, Stratum, elements, record

if TYPE_CHECKING:
    from collections.abc import Mapping

ROOT = Path(__file__).resolve().parents[2]
HOME = ROOT / "source/evals/claims"
BENCHMARK = ROOT / "source/skills/benchmark-design/scripts/benchmark_design.py"
EXPERIMENTS: Mapping[str, Experiment] = {
    one.name: one
    for one in (
        relations.EXPERIMENT,
        relations.CONTENTS,
        reproduce.EXPERIMENT,
        typecheck.EXPERIMENT,
        plan.EXPERIMENT,
    )
}


class SuiteError(Exception):
    """A design, a run, or a result that the suite cannot use."""


@dataclass(frozen=True, slots=True)
class Design:
    """One design file, as the runner needs it. `benchmark_design.py` owns its full contract."""

    experiment: Experiment
    path: Path
    model: str
    effort: str
    digest: str
    # The digest of every prompt, file, and key of every planned case, from `held`.
    cases: str
    strata: Mapping[Stratum, tuple[str, ...]]

    @property
    def directory(self) -> Path:
        return self.path.parent

    def build(self) -> list[Case]:
        return [
            self.experiment.build(name, stratum)
            for stratum, names in self.strata.items()
            for name in names
        ]

    def frozen(self) -> str:
        """The digest that was recorded before the first session."""
        return (self.directory / "frozen").read_text("utf-8").strip()


def read_design(name: str) -> Design:
    if name not in EXPERIMENTS:
        message = f"unknown claim {name!r}: choose from {', '.join(EXPERIMENTS)}"
        raise SuiteError(message)
    path = HOME / name / "design.json"
    document = record(json.loads(path.read_text("utf-8")))
    held, strata = record(document.get("held")), record(document.get("strata"))
    missing = [name for name in ("model", "effort", "cases") if name not in held]
    missing += [stratum for stratum in Stratum if stratum not in strata]
    if missing:
        message = f"{path}: needs {', '.join(missing)}"
        raise SuiteError(message)
    text = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return Design(
        experiment=EXPERIMENTS[name],
        path=path,
        model=str(held["model"]),
        effort=str(held["effort"]),
        digest=hashlib.sha256(text.encode()).hexdigest(),
        cases=str(held["cases"]),
        strata={
            stratum: tuple(str(one) for one in elements(record(strata[stratum]).get("cases")))
            for stratum in Stratum
        },
    )


def digest_of(cases: list[Case]) -> str:
    """One digest for the planned cases and for the programs that grade them."""
    checks = ROOT / "tools/claims/checks"
    used = sorted({case.check for case in cases})
    programs = [checks / f"{check}.py" for check in used]
    # This check hands each part to a probe, and the probes share files.
    if Check.MINED in used:
        programs += sorted((checks / "probes").glob("*.py"))
    parts = [case.text() for case in cases]
    parts += [program.read_text("utf-8") for program in programs]
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


def problems(design: Design) -> list[str]:
    """Why this design cannot run or be reported now."""
    found: list[str] = []
    if design.digest != design.frozen():
        found.append(f"the design has the digest {design.digest}, not the frozen one")
    if (held := digest_of(design.build())) != design.cases:
        found.append(f"the cases have the digest {held}, and the design holds {design.cases}")
    return found


def mixed(design: Design) -> list[Case]:
    """The planned cases in an order that does not follow the strata."""
    return Draw(f"order/{design.digest}").order(design.build())


def benchmark(*arguments: str) -> tuple[int, str]:
    """The status and output of the skill `benchmark-design`'s command, which owns the tests."""
    done = subprocess.run(
        [sys.executable, str(BENCHMARK), *arguments], capture_output=True, text=True, check=False
    )
    return done.returncode, done.stdout.strip()
