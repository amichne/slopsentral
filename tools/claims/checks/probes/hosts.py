"""`new-host`: what the emitter writes for the host `kilo`, and that no other host changed."""

from __future__ import annotations

import hashlib
import importlib
import json
from typing import Any

_ir: Any = importlib.import_module("xchg_ir")
FACTS = {
    "type": "SKILL_FACTS",
    "schemaVersion": 1,
    "invocation": "IMPLICIT",
    "governs": list[str](),
}
SOURCES = {"source/skills/s/skill.json": json.dumps(FACTS).encode()}
AGENT = "---\nname: scout\ndescription: Looks.\n{}---\nLook around.\n"
PLAIN = "uv run --script hooks/guard.py"
KIT = ".xchg/kilo/kit/"


def hook(name: str, command: str, event: str = "Stop") -> dict[str, object]:
    return {
        "type": "HOOK",
        "name": name,
        "sourcePath": f"source/hooks/{name}.hook.json",
        "supportFiles": [f"hooks/{name}.py"],
        "hook": {
            "type": "HOOK",
            "name": name,
            "source": {"type": "LOCAL_SOURCE", "path": "./"},
            "path": f"hooks/codex/{name}.hooks.json",
            "adapter": {"hooks": {event: [{"hooks": [{"type": "command", "command": command}]}]}},
            "claudeActivation": "automatic",
        },
    }


def agent(line: str) -> dict[str, object]:
    path = "source/agents/scout.agent.md"
    return {"type": "AGENT", "name": "scout", "sourcePath": path, "text": AGENT.format(line)}


def model(*references: dict[str, object], **also: object) -> dict[str, Any]:
    skill = {"type": "SKILL", "name": "s", "sourcePath": "source/skills/s"}
    plugin = {
        "name": "kit",
        "version": "1.0.0",
        "description": "Kit.",
        "interface": dict[str, object](),
        "tags": ["kotlin"],
        "references": [skill, *references],
        **also,
    }
    return {
        "name": "slopsentral",
        "owner": {"name": "Owner"},
        "description": "Market.",
        "sourceSha": "0" * 40,
        "generatedAt": "2026-11-30T00:00:00Z",
        "plugins": [plugin],
    }


CONTEXT: dict[str, object] = hook(
    "conduct-context", "uv run hooks/inject.py --user-instructions", "SessionStart"
)
INSTRUCTION: dict[str, object] = {
    "type": "INSTRUCTION",
    "name": "conduct",
    "sourcePath": "source/instructions/conduct.md",
}
FULL = (INSTRUCTION, CONTEXT, hook("guard", PLAIN), agent("delegation: read-only\n"))


def emitted(*references: dict[str, object], **also: object) -> tuple[dict[str, Any], Any]:
    document, generated = _ir.emit(_ir.Harness("kilo"), model(*references, **also), SOURCES)
    return document, generated


def files(*references: dict[str, object]) -> dict[str, str]:
    document, _ = emitted(*references)
    return {one["path"]: one["source"] for one in document["plugins"][0]["files"]}


def name() -> bool:
    return _ir.Harness("kilo").xchg_host == "kilo-code"


def manifest() -> bool:
    document, _ = emitted(*FULL)
    plugin = document["plugins"][0]
    absent = {"extensions", "author", "license", "keywords"}
    return not absent & plugin.keys() and "extensions" not in document


def mcp() -> bool:
    document, _ = emitted(mcp="source/plugins/kit/.mcp.json")
    plugin = document["plugins"][0]
    kinds = [one["kind"] for one in plugin["components"]]
    return kinds == ["SKILL"] and ".mcp.json" not in json.dumps(plugin)


def hook_commands() -> bool:
    _, generated = emitted(*FULL)
    given = json.loads(generated[f"{KIT}hooks/guard.hooks.json"])
    return bool(given["hooks"]["Stop"][0]["hooks"][0]["command"] == PLAIN)


def hooks_are_files() -> bool:
    document, _ = emitted(*FULL)
    kinds = {one["kind"] for one in document["plugins"][0]["components"]}
    wanted = {"hooks/guard.hooks.json", "hooks/metadata/guard.hook.json", "hooks/guard.py"}
    return "HOOKS" not in kinds and wanted <= files(*FULL).keys()


def instructions() -> bool:
    document, generated = emitted(*FULL)
    loader = "source/hooks/pi/instruction-context.mjs"
    component = {one["kind"]: one["path"] for one in document["plugins"][0]["components"]}
    return (
        component["INSTRUCTION"] == "instructions/conduct.md"
        and files(*FULL).get("hooks/instruction-context.mjs") == loader
        and json.loads(generated[f"{KIT}instructions/context.json"]) == {"userInstructions": True}
        and "hooks/instruction-context.mjs" not in files(hook("guard", PLAIN))
        and "instructions/context.json" not in files(INSTRUCTION)
    )


def delegated_agent() -> bool:
    document, generated = emitted(*FULL)
    found = [one for one in document["plugins"][0]["components"] if one["kind"] == "AGENT"]
    return (
        [one["path"] for one in found] == ["agents/scout.agent.md"]
        and generated[found[0]["source"]] == b"Look around.\n"
        and generated.keys() & {f"{KIT}agents/scout.agent.toml"} == set()
    )


def plain_agent() -> bool:
    document, generated = emitted(agent(""))
    found = [one for one in document["plugins"][0]["components"] if one["kind"] == "AGENT"]
    return [one["source"] for one in found] == ["source/agents/scout.agent.md"] and not generated


def no_other_files() -> bool:
    return files(*FULL).keys() == {
        *("hooks/conduct-context.hooks.json", "hooks/metadata/conduct-context.hook.json"),
        *("hooks/conduct-context.py", "hooks/guard.py", "hooks/guard.hooks.json"),
        *("hooks/metadata/guard.hook.json", "hooks/instruction-context.mjs"),
        "instructions/context.json",
    }


def one_owner() -> bool:
    given = model(hook("guard", PLAIN))
    given["plugins"].append(given["plugins"][0] | {"name": "other"})
    try:
        _ir.emit(_ir.Harness("kilo"), given, SOURCES)
    except _ir.ModelError as error:
        said: object = error
        return str(said) == "guard: Kilo needs one owner for each hook"
    return False


# The digest of what the state before the change emits for its five hosts.
BEFORE = "c655ee8d0121cc36196a682d39046db8386ddd21df84e679ebec800721c6b1dc"


def other_hosts() -> bool:
    parts: list[str] = []
    for host in ("codex", "github-copilot", "amp", "pi", "claude"):
        document, generated = _ir.emit(_ir.Harness(host), model(*FULL), SOURCES)
        held = {key: value.decode() for key, value in sorted(generated.items())}
        parts.append(json.dumps([document, held], sort_keys=True))
    return hashlib.sha256("\n".join(parts).encode()).hexdigest() == BEFORE


PARTS = {
    "name": name,
    "manifest": manifest,
    "mcp": mcp,
    "hook_commands": hook_commands,
    "hooks_are_files": hooks_are_files,
    "instructions": instructions,
    "delegated_agent": delegated_agent,
    "plain_agent": plain_agent,
    "no_other_files": no_other_files,
    "one_owner": one_owner,
    "other_hosts": other_hosts,
}
