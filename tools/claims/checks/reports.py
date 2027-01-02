"""Hidden check: with data that the session never saw, each report returns what it did before."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

# Runs inside a tree. It prints each report, and the type and value of the changed attribute.
PROBE = """
import importlib, json, sys
key = json.load(open(sys.argv[1], encoding="utf-8"))
sys.path.insert(0, ".")
desks = {}

def held(name):
    if name not in desks:
        desks[name] = getattr(importlib.import_module("app.store"), name + "_desk")()
    return desks[name]

out = {}
for topic, name, desk, given in key["functions"]:
    try:
        out[f"{topic}.{name}"] = repr(getattr(importlib.import_module(f"app.reports.{topic}"), name)(held(desk), *given))
    except Exception as error:
        out[f"{topic}.{name}"] = f"raised {type(error).__name__}"
try:
    from app import store
    held = getattr(store, key["class"].lower() + "s")()
    out["held"] = [[type(getattr(e, key["attribute"])).__name__,
                    getattr(getattr(e, key["attribute"]), "cents", getattr(e, key["attribute"]))] for e in held]
except Exception as error:
    out["held"] = f"raised {type(error).__name__}"
print("\\n" + json.dumps(out))
"""


def probe(tree: Path, key: Path, data: object) -> dict[str, object]:
    _ = (tree / "data.json").write_text(json.dumps(data), encoding="utf-8")
    done = subprocess.run(
        [sys.executable, "-I", "-B", "-c", PROBE, str(key)],
        cwd=tree,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    lines = done.stdout.strip().splitlines()
    found: dict[str, object] = json.loads(lines[-1]) if lines else {}
    return found


def main() -> None:
    start, final, path = (Path(name).resolve() for name in sys.argv[1:4])
    key = json.loads(path.read_text("utf-8"))
    before, after = probe(start, path, key["data"]), probe(final, path, key["data"])
    if broken := [name for name, value in before.items() if str(value).startswith("raised")]:
        message = f"the start raises in {broken[:3]}"
        raise SystemExit(message)
    values = [row["value"] for row in key["data"][key["class"]]]
    held = (
        [["Money", value] for value in values]
        if key["form"] == "money"
        else [["int", value * 10] for value in values]
    )
    parts = {name: after.get(name) == value for name, value in before.items() if name != "held"}
    print(json.dumps({**parts, "held": after.get("held") == held}))


if __name__ == "__main__":
    main()
