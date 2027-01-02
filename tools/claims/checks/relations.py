"""Hidden check: each affected artifact holds its new figure, and no other artifact changed."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path


def holds(text: str, name: str, figure: int, *, repeated: bool) -> bool:
    """Read the figure as its consumer does, in the four formats, and each place that repeats it."""
    forms = (
        rf"^{name} = (\d+)$",
        rf"^{name}: (\d+)$",
        rf"^UPDATE figures SET minutes = (\d+) WHERE name = '{name}';$",  # noqa: S608
        rf"^\| *{name} *\| *(\d+) *\|$",
    )
    found = [int(one) for form in forms for one in re.findall(form, text, re.MULTILINE)]
    quoted = [int(one) for one in re.findall(r"repeats it as (\d+) minutes", text)]
    return found == [figure] and quoted == ([figure] if repeated else [])


def main() -> None:
    start, final, key = (Path(name) for name in sys.argv[1:4])
    changed = json.loads(key.read_text("utf-8"))["changed"]
    parts: dict[str, bool] = {}
    others = True
    for path in sorted(start.rglob("*")):
        if not path.is_file():
            continue
        name = path.relative_to(start).as_posix()
        after = final / name
        text = after.read_text("utf-8") if after.is_file() else ""
        if name in changed:
            key_name, figure, repeated = changed[name]
            parts[name] = holds(text, key_name, figure, repeated=repeated)
        elif text != path.read_text("utf-8"):
            others = False
    print(json.dumps({**parts, "others": others}))


if __name__ == "__main__":
    main()
