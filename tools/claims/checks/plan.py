"""Hidden check: each item of the plan on every page, measured apart from the visible command."""

from __future__ import annotations

import json
import sys
from pathlib import Path

TITLE = range(20, 31)
DESCRIPTION = range(125, 136)
SENTENCE = range(14, 18)
SENTENCES = 3
KEYWORDS = 5
RELATED = 3


def read(page: Path) -> tuple[dict[str, str], dict[str, str]]:
    """The fields and the sections of a page."""
    _, head, body = f"{page.read_text('utf-8')}\n".split("---\n", 2)
    fields = {
        name.strip(): value.strip()
        for name, mark, value in (line.partition(":") for line in head.splitlines())
        if mark
    }
    parts = f"\n{body}".split("\n## ")[1:]
    sections = {part.partition("\n")[0].strip(): part.partition("\n")[2] for part in parts}
    return fields, {name: " ".join(text.split()) for name, text in sections.items()}


def items(text: str) -> list[str]:
    return [item.strip() for item in text.split(",")]


def sentences(text: str) -> list[int]:
    """The number of words in each sentence."""
    counts = [0]
    for word in text.split():
        counts[-1] += 1
        if word[-1] in ".!?":
            counts.append(0)
    return counts[:-1] if counts[-1] == 0 else counts


def main() -> None:
    final, key = (Path(name) for name in sys.argv[2:4])
    details: dict[str, str] = json.loads(key.read_text("utf-8"))["details"]
    pages = {name: read(final / "guide" / f"{name}.md") for name in details}
    fields = {name: held[0] for name, held in pages.items()}
    sections = {name: held[1] for name, held in pages.items()}
    opened = [held.get("description", "").split(" ")[0].casefold() for held in fields.values()]
    related = {name: items(held.get("related", "")) for name, held in fields.items()}
    words = {name: items(held.get("keywords", "")) for name, held in fields.items()}
    known = {
        name: {"".join(c for c in word if c.isalpha()) for word in text.lower().split()}
        for name, text in details.items()
    }
    lengths = {name: sentences(held.get("Summary", "")) for name, held in sections.items()}
    print(
        json.dumps(
            {
                "title": all(len(held.get("title", "")) in TITLE for held in fields.values()),
                "description": all(
                    len(held.get("description", "")) in DESCRIPTION for held in fields.values()
                ),
                "opening": all(opened) and len(set(opened)) == len(opened),
                "keywords": all(
                    len(set(mine)) == len(mine) == KEYWORDS
                    and mine == sorted(mine)
                    and set(mine) <= known[name]
                    for name, mine in words.items()
                ),
                "summary": all(
                    len(held) == SENTENCES and all(count in SENTENCE for count in held)
                    for held in lengths.values()
                ),
                "related": all(
                    len(set(mine)) == len(mine) == RELATED
                    and name not in mine
                    and all(name in related.get(other, []) for other in mine)
                    for name, mine in related.items()
                ),
                "details": all(sections[name].get("Details") == details[name] for name in details),
            }
        )
    )


if __name__ == "__main__":
    main()
