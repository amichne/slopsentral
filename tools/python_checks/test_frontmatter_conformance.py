"""The frontmatter reader of the source validator agrees with a YAML parser.

Hosts read the frontmatter of a skill or an agent with a YAML parser. `readFrontmatterFields` in
`tools/frontmatter.mjs` accepts part of YAML, and each text that it accepts must have the same
value for the parser and for the agent reader of `tools/xchg_ir.py`.
"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path
from random import Random
from typing import TYPE_CHECKING, cast

import pytest
import yaml

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

ROOT = Path(__file__).resolve().parents[2]
READER = """
import { readFileSync } from 'node:fs';
import { delimitFrontmatter, readFrontmatterFields } from './tools/frontmatter.mjs';
const keys = new Set(['name', 'description', 'model', 'delegation', 'disable-model-invocation']);
const texts = JSON.parse(readFileSync(0, 'utf8'));
console.log(JSON.stringify(texts.map(text => {
  const frontmatter = delimitFrontmatter(text);
  if (frontmatter.type !== 'FRONTMATTER') return null;
  const { fields, rejected } = readFrontmatterFields(frontmatter.text, keys, { comments: true });
  return rejected.length ? null : Object.fromEntries(fields);
})));
"""
# Parts of a value. YAML gives most of them a meaning somewhere in a line.
PIECES = (
    *("a", "Use", "Explicit-only", "true", "no", "null", "1", "1e3", "2026-12-31", "~", "\u00e9"),
    *(" ", " ", " ", "  ", ":", ": ", "#", " #", "-", "- ", "?", "? ", ",", ".", "/", "\u2014"),
    *('"', '"', "'", "'", "''", "\\", '\\"', "\\\\", "\\n", "\\/", "\\u0041", "\\x41", "\\ud83d"),
    *("[", "]", "{", "}", "&", "*", "!", "|", ">", "%", "@", "`", "=", "<<", "---", "..."),
    *("\t", "\u0000", "\u007f", "\u0085", "\u00a0", "\u2028", "\u2029", "\ufeff", "\U0001f600"),
)
SAMPLE = 20000


def samples() -> list[str]:
    """Frontmatter with one generated plain value, quoted value, or comment in each text."""
    random = Random(0)  # noqa: S311 - a repeatable sample, not a secret
    lines = ["description: Explicit-only: text", 'description: "Explicit-only: text"']
    for _ in range(SAMPLE):
        text = "".join(random.choices(PIECES, k=random.randint(1, 5)))
        lines.append("description:" + random.choice(("", " ", " a", " a")) + text)
        lines.append("description: " + random.choice(('"{}"', "'{}'")).format(text))
        lines.append("#" + text)
    return [f"---\nname: example\n{line}\nmodel: sonnet\n---\n" for line in lines]


def read(texts: Sequence[str]) -> list[dict[str, str] | None]:
    """What the validator's reader gives for each text; None when it refuses the text."""
    result = subprocess.run(
        ("node", "--input-type=module", "--eval", READER),
        cwd=ROOT,
        input=json.dumps(texts),
        capture_output=True,
        text=True,
        check=True,
    )
    fields: list[dict[str, str] | None] = json.loads(result.stdout)
    return fields


def parsed(text: str) -> object:
    """What a YAML parser gives for the frontmatter, or the name of its error."""
    try:
        return cast("object", yaml.safe_load(text.removeprefix("---\n").partition("\n---\n")[0]))
    except (yaml.YAMLError, ValueError) as error:
        return type(error).__name__


@pytest.fixture
def agent_reader(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], dict[str, str]]:
    monkeypatch.setattr(sys, "path", [str(ROOT / "tools"), *sys.path])
    module = importlib.import_module("xchg_ir")
    return cast("Callable[[str], dict[str, str]]", module.frontmatter)


def test_every_accepted_line_means_the_same_to_each_reader(
    agent_reader: Callable[[str], dict[str, str]],
) -> None:
    texts = samples()
    accepted = [
        (text, given) for text, given in zip(texts, read(texts), strict=True) if given is not None
    ]
    # Fewer cases, or none that is refused, would prove little.
    assert SAMPLE // 10 < len(accepted) < len(texts)
    differing = [
        (text, given)
        for text, given in accepted
        if parsed(text) != given or agent_reader(text) != given
    ]
    assert differing[:5] == []


def test_the_authored_frontmatter_means_the_same_to_a_yaml_parser() -> None:
    files = [
        *(ROOT / "source/skills").glob("*/SKILL.md"),
        *(ROOT / "source/agents").rglob("*.agent.md"),
    ]
    assert files
    policy = "disable-model-invocation"
    for file, given in zip(files, read([file.read_text() for file in files]), strict=True):
        assert given is not None, file
        stated = {policy: given[policy] == "true"} if policy in given else {}
        assert parsed(file.read_text()) == given | stated, file
