"""The bundled rules, their tiers, and their fixtures agree, under the pinned Vale."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from assess_text import GENERATED_RULES, LEVELS, TIERS

POLICY = Path(__file__).resolve().parents[2] / "assets/vale"
RULES = POLICY / "styles/Slopsentral"


def vale() -> str:
    binary = os.environ.get("VALE_BIN")
    assert binary, (
        "Set VALE_BIN to the pinned Vale 3.24.0; the policy fixtures need the real engine."
    )
    return binary


def bundled() -> dict[str, str]:
    return {
        f"Slopsentral.{path.stem}": path.read_text(encoding="utf-8")
        for path in sorted(RULES.glob("*.yml"))
        if not path.name.endswith(".test.yml")
    }


def test_every_rule_has_exactly_one_tier_and_its_level() -> None:
    rules = bundled()
    assert set(rules) | GENERATED_RULES == set(TIERS)
    for name, text in rules.items():
        levels = re.findall(r"^level: (\w+)$", text, re.MULTILINE)
        assert levels == [LEVELS[TIERS[name]]], name


def test_no_bundled_rule_or_config_uses_the_warning_level() -> None:
    for path in POLICY.rglob("*"):
        if path.is_file() and path.suffix in {".yml", ".ini"}:
            assert not re.search(
                r"(?m)^\s*(?:level|MinAlertLevel)\s*[:=]\s*warning", path.read_text()
            )


def test_every_rule_has_a_flagged_case_and_a_near_miss() -> None:
    for name, text in bundled().items():
        cases = text.split("\ntests:\n", 1)
        assert len(cases) == 2, f"{name} has no fixture cases"
        assert f":{name}:" in cases[1], f"{name} has no case that it must flag"
        assert '    want: ""' in cases[1], f"{name} has no near-miss that it must not flag"


def test_rule_fixtures_pass_under_the_pinned_engine() -> None:
    # Project cases in *.test.yml read the bundled .vale.ini, so run from the policy root.
    result = subprocess.run(
        [vale(), "test", "--coverage", "styles"],
        cwd=POLICY,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0 failed" in result.stdout + result.stderr
