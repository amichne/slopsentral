"""`shared-file`: a projection that must change a file of two components _rejects."""

from __future__ import annotations

import importlib
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

_ir: Any = importlib.import_module("xchg.ir")
_HOSTS: Any = importlib.import_module("xchg.hosts").HOSTS
_value: Any = importlib.import_module("xchg.jsonvalue")
FILE = "skills/review/SKILL.md"
SOURCE = "source/SKILL.md"
TEXT = "---\nname: review\ndescription: Look.\n---\nFind it.\n"
EXPLICIT: str = TEXT.replace("Look.\n", "Look.\ndisable-model-invocation: true\n")
HOOKS = '{"version": 1, "hooks": {"agentStop": [{"type": "command", "bash": "true"}]}}'
_SKILL = _ir.Skill(
    "review", "skills/review", "source", invocation=_ir.Invocation.EXPLICIT_ONLY, governs=()
)
_IMPLICIT = replace(_SKILL, invocation=_ir.Invocation.IMPLICIT)
_AGENT = _ir.Agent(
    "review",
    FILE,
    SOURCE,
    description="Look.",
    tools=_ir.EveryTool(),
    model=_ir.InheritedModel(),
    skills=(),
)
_READER = replace(_AGENT, tools=_ir.OnlyTools((_ir.Capability.READ,)))
OTHERS = {
    "command": _ir.Command("review", FILE, SOURCE),
    "hooks": _ir.Hooks("review", FILE, SOURCE),
    "mcp": _ir.Mcp("review", FILE, SOURCE),
    "instruction": _ir.Instruction("review", FILE, SOURCE),
}


def _projected(
    text: str,
    *components: Any,  # noqa: ANN401 - types of the code under test
    target: str,
    origin: str = "claude",
    also: dict[str, str] | None = None,
) -> str | dict[str, Any]:
    """The files of a projection, or the code of its rejection."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name, content in {"SKILL.md": text, **(also or {})}.items():
            (root / "source" / name).parent.mkdir(parents=True, exist_ok=True)
            _ = (root / "source" / name).write_text(content)
        plugin = _ir.Plugin("kit", _ir.ComposedSource(), version="1.0.0", components=components)
        market = _ir.Marketplace(origin, "tools", (plugin,))
        try:
            files: dict[str, Any] = _HOSTS[target].project(market, root).files
        except _value.Rejected as rejection:
            code: object = rejection.code
            return str(code)
        return files


def _rejects(text: str, *components: Any, **more: Any) -> Callable[[], bool]:  # noqa: ANN401
    return lambda: _projected(text, *components, **more) == "OUTPUT_CONFLICT"


def text_of(name: str) -> str:
    return '{"hooks": {}}' if name == "hooks" else TEXT


def copied() -> bool:
    files = _projected(EXPLICIT, _SKILL, _AGENT, target="claude")
    return isinstance(files, dict) and files[f"plugins/kit/{FILE}"].data.decode() == EXPLICIT


def other_file() -> bool:
    agent = replace(_READER, path="skills/review/agents/critic.md")
    files = _projected(EXPLICIT, _SKILL, agent, target="copilot")
    tree = ".github/plugin/kit/"
    return (
        isinstance(files, dict)
        and b"tools: [read]" in files[f"{tree}skills/review/agents/critic.md"].data
        and files[tree + FILE].data.decode() == EXPLICIT
    )


def own_policy_file() -> bool:
    """Codex has the policy in a file of its own, so nothing changes the shared one."""
    return all(
        isinstance(_projected(text_of(name), _SKILL, one, target="codex", origin="codex"), dict)
        for name, one in OTHERS.items()
    )


def _reader_at(name: str) -> Any:  # noqa: ANN401
    return replace(_READER, path=f"skills/review/{name}", source=f"source/{name}")


FACTS = '{"type": "SKILL_FACTS", "schemaVersion": 1, "invocation": "EXPLICIT_ONLY", "governs": []}'
POLICY = "policy:\n  allow_implicit_invocation: false\n"
PARTS: dict[str, Callable[[], bool]] = {
    "agent_over_skill": _rejects(EXPLICIT, _SKILL, _AGENT, target="copilot"),
    "agent_over_found_skill": _rejects(EXPLICIT, _AGENT, target="claude", origin="copilot"),
    "agent_over_implicit_skill": _rejects(TEXT, _READER, _IMPLICIT, target="copilot"),
    **{
        f"agent_over_{name}": _rejects(text_of(name), _READER, one, target="copilot")
        for name, one in OTHERS.items()
    },
    **{
        f"skill_over_{name}": _rejects(text_of(name), _SKILL, one, target="claude")
        for name, one in OTHERS.items()
    },
    "skill_over_agent": _rejects(TEXT, _SKILL, _AGENT, target="pi", origin="pi"),
    "agent_over_translated_hooks": _rejects(
        HOOKS,
        replace(_READER, path="agents/review.md"),
        _ir.Hooks("review", "agents/review.md", SOURCE),
        target="claude",
        origin="copilot",
    ),
    "directory": _rejects(
        TEXT, _READER, _ir.Command("review", "skills/review", "source"), target="copilot"
    ),
    "sidecar": _rejects(
        EXPLICIT, _SKILL, _reader_at("skill.json"), target="copilot", also={"skill.json": FACTS}
    ),
    "policy_file": _rejects(
        EXPLICIT,
        _SKILL,
        _reader_at("agents/openai.yaml"),
        target="copilot",
        also={"agents/openai.yaml": POLICY},
    ),
    "copied": copied,
    "other_file": other_file,
    "own_policy_file": own_policy_file,
}
