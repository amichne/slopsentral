#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["pyyaml==6.0.3"]
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
from __future__ import annotations

import sys
from pathlib import Path
from typing import TypeGuard

try:
    import yaml
except ImportError:
    _ = sys.stderr.write(
        "FAIL PyYAML is required to parse OpenAPI YAML examples. "
        "Run this file with `uv run --locked --script`.\n"
    )
    sys.exit(1)


REFERENCE_DIR = Path(__file__).resolve().parent.parent / "references"


def main() -> int:
    try:
        files = sorted(
            path for path in REFERENCE_DIR.iterdir() if path.name.endswith(".openapi.yaml")
        )
    except OSError as error:
        _ = sys.stderr.write(f"FAIL {REFERENCE_DIR}: {error.strerror}\n")
        return 1
    if not files:
        _ = sys.stderr.write(f"FAIL no OpenAPI YAML examples found under {REFERENCE_DIR}\n")
        return 1

    failures: list[str] = []
    for path in files:
        try:
            with path.open("r", encoding="utf-8") as handle:
                document: object = yaml.safe_load(handle)
        except yaml.YAMLError as error:
            failures.append(f"{path}: YAML parse failed: {error}")
            continue
        except OSError as error:
            failures.append(f"{path}: {error.strerror}")
            continue
        scan_contract(document, [path.name], failures)

    if failures:
        for failure in failures:
            _ = sys.stderr.write(f"FAIL {failure}\n")
        return 1

    for path in files:
        print(f"OK {path.relative_to(REFERENCE_DIR.parent)}")
    return 0


def is_mapping(value: object) -> TypeGuard[dict[object, object]]:
    return isinstance(value, dict)


def is_sequence(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def scan_contract(value: object, path: list[str | int], failures: list[str]) -> None:
    if is_mapping(value):
        for key, child in value.items():
            key_text = str(key)
            child_path = [*path, key_text]
            if key_text == "nullable":
                failures.append(f"{format_path(child_path)}: nullable is forbidden")
            if key_text == "default" and child is None:
                failures.append(f"{format_path(child_path)}: default null is forbidden")
            if key_text == "type" and is_sequence(child) and "null" in child:
                failures.append(f"{format_path(child_path)}: type unions cannot include null")
            scan_contract(child, child_path, failures)
        return

    if is_sequence(value):
        for index, child in enumerate(value):
            scan_contract(child, [*path, index], failures)
        return

    if value is None:
        failures.append(f"{format_path(path)}: literal null is forbidden")


def format_path(parts: list[str | int]) -> str:
    rendered = "$"
    for part in parts:
        if isinstance(part, int):
            rendered += f"[{part}]"
        else:
            rendered += f".{part}"
    return rendered


if __name__ == "__main__":
    raise SystemExit(main())
