from __future__ import annotations

import json
from typing import TypeGuard

from ci_actions_types import ObserverError


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    # Every value comes from `json.loads`, so its keys are strings.
    return isinstance(value, dict)


def is_array(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def required_text(values: dict[str, object], key: str, source: str) -> str:
    value = normalized(values.get(key))
    if not value:
        raise ObserverError(f"{source} output is missing {key}")
    return value


def parse_json(raw: str, source: str) -> object:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ObserverError(f"{source} returned invalid JSON") from exc


def normalized(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()
