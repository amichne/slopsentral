"""Find the effects of authored Python programs that no fault case reaches."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import fault_sweep

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

CASES = Path("tools/python_checks/fault_cases")
UNSWEPT = CASES / "unswept.tsv"
RULE = "NO_FAULT_CASE"


@dataclass(frozen=True, slots=True)
class Coverage:
    """The line of each effect in each file that no case file names."""

    files: int
    unswept: Mapping[str, Sequence[int]]

    def report(self) -> Mapping[str, object]:
        """The report that `finding_baseline.py` compares with its baseline."""
        findings = [
            {"path": path, "line": line, "rule": RULE}
            for path, lines in sorted(self.unswept.items())
            for line in lines
        ]
        return {"schema_version": 1, "files": self.files, "unparsed": [], "findings": findings}


def case_files(root: Path) -> list[Path]:
    return sorted((root / CASES).glob("*.json"))


def swept(root: Path) -> set[str]:
    """Each program of a case file, and the modules beside it that the case file names."""
    subjects = [fault_sweep.read_subject(path) for path in case_files(root)]
    return {
        (Path(subject.program).parent / name).as_posix()
        for subject in subjects
        for name in (Path(subject.program).name, *subject.modules)
    }


def is_test(path: str) -> bool:
    """Tests and the programs that they run are not delivered, so their failures harm nobody."""
    parts = Path(path)
    return "tests" in parts.parts or parts.name.startswith("test_") or parts.name == "conftest.py"


def examine(root: Path, sources: Iterable[str]) -> Coverage:
    covered = swept(root)
    unswept: defaultdict[str, list[int]] = defaultdict(list)
    files = [path for path in sources if not is_test(path)]
    for path in files:
        if path not in covered:
            for effect in fault_sweep.written_effects(root / path, path):
                unswept[path].append(effect.lines.start)
    return Coverage(len(files), unswept)
