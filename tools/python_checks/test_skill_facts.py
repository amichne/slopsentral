"""`governs` patterns run in JavaScript and in Python, so both dialects must read them alike."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_every_governed_example_matches_its_pattern_in_python() -> None:
    sidecars = sorted((ROOT / "source/skills").glob("*/skill.json"))
    governed = [
        (path.parent.name, str(entry["pattern"]), str(entry["example"]))
        for path in sidecars
        for entry in json.loads(path.read_text(encoding="utf-8"))["governs"]
    ]
    assert governed, "no skill governs an action, so nothing was checked"
    assert [entry for entry in governed if re.search(entry[1], entry[2]) is None] == []
