"""The frontmatter reader of the source validator agrees with a YAML parser.

Hosts read the frontmatter of a skill or an agent with a YAML parser. `readFrontmatterFields` in
`tools/frontmatter.mjs` accepts part of YAML, and each text that it accepts must have the same
value for the parser and for the agent reader of `tools/xchg_ir.py`.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from random import Random
from typing import TYPE_CHECKING

import pytest
import yaml

# The modules in `tools` import each other by name. The end of the path hides no other module.
sys.path.append(str(Path(__file__).resolve().parents[1]))

from xchg_ir import ModelError, frontmatter

if TYPE_CHECKING:
    from collections.abc import Sequence

ROOT = Path(__file__).resolve().parents[2]
READER = """
import { readFileSync } from 'node:fs';
import { delimitFrontmatter, readAgentFrontmatter, readFrontmatterFields } from './tools/frontmatter.mjs';
const keys = new Set(['name', 'description', 'disable-model-invocation']);
const { agent, texts } = JSON.parse(readFileSync(0, 'utf8'));
console.log(JSON.stringify(texts.map(text => {
  const frontmatter = delimitFrontmatter(text);
  if (frontmatter.type !== 'FRONTMATTER') return null;
  const { fields, skills, rejected } = agent ? readAgentFrontmatter(frontmatter.text)
    : { ...readFrontmatterFields(frontmatter.text, keys), skills: [] };
  return rejected.length ? null : { ...Object.fromEntries(fields), ...(skills.length ? { skills } : {}) };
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
    return [f"---\nname: example\n{line}\ndelegation: writer\n---\n" for line in lines]


def read(texts: Sequence[str], *, agent: bool) -> list[dict[str, object] | None]:
    """What the validator's reader gives for each text; None when it refuses the text."""
    result = subprocess.run(
        ("node", "--input-type=module", "--eval", READER),
        cwd=ROOT,
        input=json.dumps({"agent": agent, "texts": texts}),
        capture_output=True,
        text=True,
        check=True,
    )
    fields: list[dict[str, object] | None] = json.loads(result.stdout)
    return fields


def parsed(text: str) -> object:
    """What a YAML parser gives for the frontmatter, or the name of its error."""
    try:
        value: object = yaml.safe_load(text.removeprefix("---\n").partition("\n---\n")[0])
    except (yaml.YAMLError, ValueError) as error:
        return type(error).__name__
    return value


def emitted(text: str) -> dict[str, object]:
    """What the reader of the emitter gives, in the shape that a YAML parser gives."""
    header = frontmatter(text)
    return {**header.fields, **({"skills": list(header.skills)} if header.skills else {})}


def test_every_accepted_line_means_the_same_to_each_reader() -> None:
    texts = samples()
    accepted = [
        (text, given)
        for text, given in zip(texts, read(texts, agent=True), strict=True)
        if given is not None
    ]
    # Fewer values, or none that is refused, would prove little. Comment lines have no value.
    values = [text for text in texts if "\ndescription:" in text]
    assert SAMPLE // 10 < sum("description" in given for _, given in accepted) < len(values)
    differing = [
        (text, given) for text, given in accepted if parsed(text) != given or emitted(text) != given
    ]
    assert differing[:5] == []


def test_the_authored_frontmatter_means_the_same_to_a_yaml_parser() -> None:
    skills = list((ROOT / "source/skills").glob("*/SKILL.md"))
    agents = list((ROOT / "source/agents").rglob("*.agent.md"))
    assert skills
    assert agents
    policy = "disable-model-invocation"
    for files, agent in ((skills, False), (agents, True)):
        texts = [file.read_text() for file in files]
        for file, text, given in zip(files, texts, read(texts, agent=agent), strict=True):
            assert given is not None, file
            stated = {policy: given[policy] == "true"} if policy in given else {}
            assert parsed(text) == given | stated, file
            if agent:
                assert emitted(text) == given, file


# The lines of a preload list, and the names that both readers give; None when both refuse them.
LISTS: dict[str, list[str] | None] = {
    "skills:\n  - tdd\n": ["tdd"],
    "skills:\n  - tdd\n  - type-driven-design\n": ["tdd", "type-driven-design"],
    "skills:\n  - tdd\n# A comment ends the list.\n": ["tdd"],
    "skills:\n  - tdd\n  - tdd\n": ["tdd", "tdd"],
    "skills: tdd\n": None,
    "skills: tdd, type-driven-design\n": None,
    "skills: [tdd, type-driven-design]\n": None,
    "skills: []\n": None,
    "skills:\n": None,
    "skills: \n  - tdd\n": None,
    "skills:\n- tdd\n": None,
    "skills:\n    - tdd\n": None,
    "skills:\n  - tdd\n\n  - type-driven-design\n": None,
    'skills:\n  - "tdd"\n': None,
    "skills:\n  - kit:tdd\n": None,
    "skills:\n  - tdd # why\n": None,
    "skills:\n  - yes\n": None,
    "skills:\n  - null\n": None,
    "skills:\n  - Tdd\n": None,
    "skills:\n  - 1e3\n": None,
    "skills:\n  - tdd\u2028  - b\n": None,
    "skills:\n  - tdd\nskills:\n  - b\n": None,
    '"skills":\n  - tdd\n': None,
    "  - tdd\n": None,
}


def test_both_readers_accept_one_form_of_a_preload_list() -> None:
    texts = [f"---\nname: example\n{lines}delegation: writer\n---\nBody\n" for lines in LISTS]
    for text, expected, given in zip(texts, LISTS.values(), read(texts, agent=True), strict=True):
        if expected is None:
            assert given is None, text
            with pytest.raises(ModelError, match="PRELOAD_FORM"):
                _ = frontmatter(text)
        else:
            stated = {"name": "example", "delegation": "writer", "skills": expected}
            assert (given, emitted(text), parsed(text)) == (stated, stated, stated), text
