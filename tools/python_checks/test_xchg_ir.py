"""The xchg IR emitter reproduces Slopsentral's projection policy byte for byte."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tools.xchg_ir import (
    Frontmatter,
    GovernedAction,
    Harness,
    ModelError,
    SkillFacts,
    agent_toml,
    agents_index,
    emit,
    frontmatter,
    keywords,
    rewritten,
    skill_facts,
    title,
)

from .decoded import table, tables

ROOT = Path(__file__).resolve().parents[2]
AGENT = "source/agents/schema-type-enforcer.agent.md"
SIDECAR = "source/skills/s/skill.json"
FACTS: dict[str, object] = {
    "type": "SKILL_FACTS",
    "schemaVersion": 1,
    "invocation": "EXPLICIT_ONLY",
    "governs": [{"action": "EDIT", "pattern": r"\.kts?$", "example": "a/Order.kt"}],
}
SOURCES = {SIDECAR: json.dumps(FACTS).encode()}


def _agent() -> dict[str, object]:
    return {
        "type": "AGENT",
        "name": "schema-type-enforcer",
        "sourcePath": AGENT,
        "text": (ROOT / AGENT).read_text(),
    }


def test_titles_keep_acronyms_and_split_separators() -> None:
    assert title("github-ci_operations") == "GitHub CI Operations"
    assert title("tdd") == "TDD"


def test_keywords_join_name_and_tags_sorted_and_unique() -> None:
    assert keywords({"name": "b", "tags": ["c", "a", "b"]}) == ["a", "b", "c"]


def test_command_paths_are_rooted_once_per_reference() -> None:
    assert rewritten("uv run --locked --script hooks/scope.py --x hooks/y.json") == (
        'uv run --locked --script "$PLUGIN_ROOT/hooks/scope.py" --x "$PLUGIN_ROOT/hooks/y.json"'
    )


def test_frontmatter_reads_plain_and_quoted_scalars() -> None:
    text = "---\nname: a\ndescription: \"x: y\"\nmodel: 'it''s'\n---\nbody\n"
    assert frontmatter(text) == Frontmatter(
        {"name": "a", "description": "x: y", "model": "it's"}, ()
    )


def test_frontmatter_reads_the_preloaded_skills_in_their_order() -> None:
    text = "---\nname: a\nskills:\n  - tdd\n  - review\nmodel: sonnet\n---\nbody\n"
    assert frontmatter(text) == Frontmatter({"name": "a", "model": "sonnet"}, ("tdd", "review"))


@pytest.mark.parametrize("text", ["name: a\n---\nbody\n", "---\nname: a\n---note: value\n"])
def test_agent_requires_complete_delimiter_lines(text: str) -> None:
    with pytest.raises(ModelError, match="Invalid agent frontmatter delimiters"):
        _ = frontmatter(text)


def test_agent_toml_matches_the_published_codex_file() -> None:
    # One publication wrote both files. The authored source can be ahead of it until the next merge.
    published = ROOT / ".agents/plugins/developer-tooling/agents/schema-type-enforcer.agent.toml"
    agent = _agent() | {"text": published.with_suffix(".md").read_text(encoding="utf-8")}
    assert agent_toml(agent) == published.read_bytes()


def _index_agent(name: str, delegation: str) -> dict[str, object]:
    path = f"source/agents/{name}.agent.md"
    text = f"---\nname: {name}\ndescription: Example\n{delegation}---\nBody\n"
    return {"type": "AGENT", "name": name, "sourcePath": path, "text": text}


@pytest.mark.parametrize(
    ("delegation", "rule"),
    [
        ("", "Treat bundled agent profiles as review criteria or focused review passes."),
        (
            "delegation: read-only\n",
            "Use the assigned profile and respect its tools and write scope.",
        ),
    ],
    ids=["review-prompt", "child-profile"],
)
def test_the_agents_index_has_exactly_this_text(delegation: str, rule: str) -> None:
    """Every sentence of `AGENTS.md`, with each section in the order of its source paths."""
    hook: dict[str, object] = {"path": "hooks/codex/scope.hooks.json"}
    plugin: dict[str, object] = {
        "name": "ci-kit",
        "description": "Kit.",
        "references": [
            {
                "type": "HOOK",
                "name": "scope",
                "sourcePath": "source/hooks/scope.hook.json",
                "hook": hook,
            },
            {"type": "SKILL", "name": "z", "sourcePath": "source/skills/z"},
            _index_agent("scout", delegation),
            {"type": "SKILL", "name": "a", "sourcePath": "source/skills/a"},
            {
                "type": "INSTRUCTION",
                "name": "conduct",
                "sourcePath": "source/instructions/conduct.md",
            },
        ],
    }
    assert agents_index(plugin).decode() == (
        "# CI Kit Plugin Instructions\n"
        "\n"
        "## Scope\n"
        "\n"
        "This generated adapter applies to the `ci-kit` plugin payload. Do not edit it directly; "
        "update the provider-neutral primitives or plugin manifest, then regenerate the "
        "marketplace output.\n"
        "\n"
        "## Runtime Boundary\n"
        "\n"
        "The source graph keeps skills, agent profiles, instructions, concepts, and hooks as "
        "independent primitives. This `AGENTS.md` adapts bundled agent and instruction primitives "
        "into a plain instruction file for runtimes that do not expose those primitive kinds "
        "directly.\n"
        "\n"
        "## Plugin Intent\n"
        "\n"
        "Kit.\n"
        "\n"
        "## Operating Rules\n"
        "\n"
        "- Treat this file as an adapter, not a new source of truth.\n"
        "- Use bundled skills for step-by-step workflows.\n"
        "- Apply bundled instructions as normative guidance when their scope matches the task.\n"
        f"- {rule}\n"
        "- Keep hook behavior in bundled hook files and runtime adapter configs.\n"
        "- When guidance conflicts with the target repository's nearest `AGENTS.md`, follow the "
        "target repository unless the user explicitly chooses this plugin's rule.\n"
        "\n"
        "## Instruction Primitives\n"
        "\n"
        "- `conduct`: `instructions/conduct.md` (source: `source/instructions/conduct.md`)\n"
        "\n"
        "## Agent Profile Primitives\n"
        "\n"
        "- `scout`: `agents/scout.agent.md` (source: `source/agents/scout.agent.md`)\n"
        "\n"
        "## Skill Primitives\n"
        "\n"
        "- `a`: `skills/a` (source: `source/skills/a`)\n"
        "- `z`: `skills/z` (source: `source/skills/z`)\n"
        "\n"
        "## Hook Primitives\n"
        "\n"
        "- `scope`: `hooks/scope.hooks.json` (source: `source/hooks/scope.hook.json`)\n"
    )


def _model() -> dict[str, object]:
    return {
        "name": "slopsentral",
        "owner": {"name": "Owner"},
        "description": "Market.",
        "sourceSha": "0" * 40,
        "generatedAt": "2026-11-30T00:00:00Z",
        "plugins": [
            {
                "name": "kit",
                "version": "1.0.0",
                "description": "Kit.",
                "interface": {},
                "tags": ["kotlin"],
                "references": [{"type": "SKILL", "name": "s", "sourcePath": "source/skills/s"}],
            }
        ],
    }


@pytest.mark.parametrize("harness", Harness)
def test_every_harness_emits_composed_ir_with_provenance(harness: Harness) -> None:
    document, generated = emit(harness, _model(), SOURCES)
    plugins = document["plugins"]
    assert isinstance(plugins, list)
    plugin = plugins[0]
    assert isinstance(plugin, dict)
    assert document["provenance"] == {
        "sourceDigest": "0" * 40,
        "generatedAt": "2026-11-30T00:00:00Z",
    }
    assert plugin["source"] == {"type": "COMPOSED"}
    assert all(name.startswith(f".xchg/{harness}/kit/") for name in generated)
    assert json.loads(json.dumps(document)) == document


@pytest.mark.parametrize("harness", Harness)
def test_a_skill_component_states_the_facts_of_its_sidecar(harness: Harness) -> None:
    document, _ = emit(harness, _model(), SOURCES)
    assert document["schemaVersion"] == 3
    assert _first_plugin(document)["components"][0] == {
        "kind": "SKILL",
        "name": "s",
        "path": "skills/s",
        "source": "source/skills/s",
        "invocation": FACTS["invocation"],
        "governs": FACTS["governs"],
    }


@pytest.mark.parametrize("harness", Harness)
def test_an_agent_component_states_the_skills_that_it_preloads(harness: Harness) -> None:
    model = _model()
    _first_plugin(model)["references"] = [_agent()]
    document, _ = emit(harness, model, SOURCES)
    assert _first_plugin(document)["components"] == [
        {
            "kind": "AGENT",
            "name": "schema-type-enforcer",
            "path": "agents/schema-type-enforcer.agent.md",
            "source": AGENT,
            "skills": [],
        }
    ]


def test_the_sidecar_reader_returns_an_owned_type() -> None:
    assert skill_facts(SOURCES, "source/skills/s") == SkillFacts(
        "EXPLICIT_ONLY", (GovernedAction("EDIT", r"\.kts?$", "a/Order.kt"),)
    )


def test_a_missing_sidecar_is_rejected_by_name() -> None:
    with pytest.raises(ModelError, match=r"^source/skills/s/skill\.json is missing$"):
        _ = emit(Harness.CLAUDE, _model(), {})


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (b"{", "Expecting property name"),
        (b"\xff", "codec can't decode"),
        (b"[]", r"\[\]"),
        (json.dumps(FACTS | {"note": 1}).encode(), "expected the fields"),
        (json.dumps({"type": "SKILL_FACTS"}).encode(), "expected the fields"),
        (json.dumps(FACTS | {"schemaVersion": 2}).encode(), "schemaVersion 1"),
        (json.dumps(FACTS | {"schemaVersion": True}).encode(), "schemaVersion 1"),
        (json.dumps(FACTS | {"invocation": "MODEL_ONLY"}).encode(), "unknown invocation"),
        (json.dumps(FACTS | {"governs": None}).encode(), "None"),
        (json.dumps(FACTS | {"governs": [{"action": "EDIT"}]}).encode(), "expected the fields"),
        (
            json.dumps(
                FACTS | {"governs": [{"action": "READ", "pattern": "a", "example": "a"}]}
            ).encode(),
            "unknown action",
        ),
        (
            json.dumps(
                FACTS | {"governs": [{"action": "EDIT", "pattern": 1, "example": "a"}]}
            ).encode(),
            "1",
        ),
    ],
)
def test_a_malformed_sidecar_is_rejected_by_name(data: bytes, reason: str) -> None:
    with pytest.raises(ModelError, match=rf"^source/skills/s/skill\.json is malformed: .*{reason}"):
        _ = emit(Harness.CLAUDE, _model(), {SIDECAR: data})


def _hook(name: str, event: str, command: str, **activation: str) -> dict[str, object]:
    group: dict[str, object] = {"hooks": [{"type": "command", "command": command, "timeout": 10}]}
    if event == "PreToolUse":
        group["matcher"] = "Bash"
    return {
        "type": "HOOK",
        "name": name,
        "sourcePath": f"source/hooks/{name}.hook.json",
        "hook": {
            "type": "HOOK",
            "name": name,
            "source": {"type": "LOCAL_SOURCE", "path": "./"},
            "path": f"hooks/codex/{name}.hooks.json",
            "adapter": {"hooks": {event: [group]}},
            **activation,
        },
    }


def _context_model() -> dict[str, object]:
    model = _model()
    plugin = _first_plugin(model)
    plugin["references"] = [
        {"type": "SKILL", "name": "s", "sourcePath": "source/skills/s"},
        {"type": "INSTRUCTION", "name": "conduct", "sourcePath": "source/instructions/conduct.md"},
        _hook(
            "conduct-context",
            "SessionStart",
            "uv run --locked --script hooks/inject-instruction-context.py "
            "--instruction conduct --user-instructions",
            claudeActivation="automatic",
        ),
        _hook(
            "guard",
            "PreToolUse",
            "uv run --locked --script hooks/guard.py",
            claudeActivation="automatic",
            codexActivation="opt-in",
        ),
        _hook("scope", "Stop", "uv run --locked --script hooks/scope.py"),
    ]
    return model


def test_claude_registers_only_hooks_that_declare_claude_activation() -> None:
    document, _ = emit(Harness.CLAUDE, _context_model(), SOURCES)
    plugin = _first_plugin(document)
    registered = {c["path"] for c in plugin["components"] if c["kind"] == "HOOKS"}
    assert registered == {"hooks/conduct-context.hooks.json", "hooks/guard.hooks.json"}
    assert "hooks/scope.hooks.json" in {file["path"] for file in plugin["files"]}


@pytest.mark.parametrize("harness", [Harness.CLAUDE, Harness.GITHUB_COPILOT])
def test_a_host_whose_hooks_xchg_writes_gets_the_authored_form(harness: Harness) -> None:
    """The document origin is `codex`, so xchg reads this form and writes the one of the host."""
    _, generated = emit(harness, _context_model(), SOURCES)
    kit = f".xchg/{harness}/kit/"
    documents = {name.removeprefix(kit) for name in generated if name.endswith("hooks.json")}
    assert documents == {
        "hooks/conduct-context.hooks.json",
        "hooks/guard.hooks.json",
        "hooks/scope.hooks.json",
    }
    command = 'uv run --locked --script "$PLUGIN_ROOT/hooks/guard.py"'
    assert json.loads(generated[kit + "hooks/guard.hooks.json"]) == {
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": "Bash",
                    "hooks": [{"type": "command", "command": command, "timeout": 10}],
                }
            ]
        }
    }


def test_pi_refuses_a_plugin_with_mcp_servers() -> None:
    """Pi has no MCP registration. xchg only reports the file, and the tree stays valid."""
    model = _model()
    _first_plugin(model)["mcp"] = "source/plugins/kit/.mcp.json"
    with pytest.raises(ModelError, match=r"^kit: Pi cannot register MCP servers$"):
        _ = emit(Harness.PI, model, SOURCES)
    document, _ = emit(Harness.CODEX, model, SOURCES)
    assert [c["path"] for c in _first_plugin(document)["components"] if c["kind"] == "MCP"] == [
        ".mcp.json"
    ]


def test_pi_refuses_a_hook_that_two_plugins_select() -> None:
    """One Pi package installs every plugin, so the hook would run twice for each event."""
    model = _context_model()
    hook = _hook("scope", "Stop", "uv run --locked --script hooks/scope.py")
    other = _first_plugin(model) | {"name": "other", "references": [hook]}
    model["plugins"] = [_first_plugin(model), other]
    with pytest.raises(ModelError, match=r"^scope: Pi needs one owner for each hook$"):
        _ = emit(Harness.PI, model, SOURCES)
    assert emit(Harness.CODEX, model, SOURCES)


def test_a_reference_of_an_unknown_kind_is_rejected() -> None:
    model = _model()
    unknown = {"type": "THEME", "name": "dark", "sourcePath": "source/themes/dark"}
    _first_plugin(model)["references"].append(unknown)
    with pytest.raises(ModelError, match=r"^kit: unknown reference kind THEME$"):
        _ = emit(Harness.CLAUDE, model, SOURCES)


@pytest.mark.parametrize(
    "interface",
    [{"brandColor": "#000000"}, {"category": "Coding"}, {"websiteURL": 1}],
    ids=["policy-value", "unknown-field", "number"],
)
def test_an_authored_interface_holds_only_links(interface: dict[str, object]) -> None:
    """Every other interface value is policy that the emitter writes."""
    model = _model()
    _first_plugin(model)["interface"] = interface
    with pytest.raises(ModelError):
        _ = emit(Harness.CODEX, model, SOURCES)


def _first_plugin(document: object) -> dict[str, Any]:
    return tables(table(document)["plugins"])[0]


def test_in_process_hosts_load_instructions_through_the_shared_loader() -> None:
    for harness in (Harness.PI, Harness.AMP):
        document, generated = emit(harness, _context_model(), SOURCES)
        files = {f["path"]: f["source"] for f in _first_plugin(document)["files"]}
        assert files["hooks/instruction-context.mjs"] == "source/hooks/pi/instruction-context.mjs"
        assert json.loads(generated[f".xchg/{harness}/kit/instructions/context.json"]) == {
            "userInstructions": True
        }
    amp, _ = emit(Harness.AMP, _context_model(), SOURCES)
    entry = _first_plugin(amp)["extensions"]["amp"]["entrypoint"]
    assert entry["instructionLoader"] == "hooks/instruction-context.mjs"


def test_pi_skips_hooks_for_events_it_never_receives() -> None:
    document, _ = emit(Harness.PI, _context_model(), SOURCES)
    components = _first_plugin(document)["components"]
    registered = {c["name"] for c in components if c["kind"] == "HOOKS"}
    assert registered == {"scope"}


def test_xchg_has_its_own_name_for_copilot_only() -> None:
    names = {harness.value: harness.xchg_host for harness in Harness}
    assert {name: host for name, host in names.items() if name != host} == {
        "github-copilot": "copilot"
    }


def test_unknown_delegation_cannot_enable_writes() -> None:
    model = _model()
    agent = _agent()
    agent["text"] = "---\nname: example\ndescription: Example\ndelegation: editor\n---\n"
    _first_plugin(model)["references"] = [agent]
    with pytest.raises(ModelError, match="Unknown delegation"):
        _ = emit(Harness.CLAUDE, model, SOURCES)


@pytest.mark.parametrize(
    "key",
    ['"delegation"', "delegaton", "delegation: writer\ndelegation", "---note: value\ndelegation"],
)
def test_ambiguous_agent_header_cannot_fall_back_to_inherited_tools(key: str) -> None:
    model = _model()
    agent = _agent()
    agent["text"] = f"---\nname: example\ndescription: Example\n{key}: read-only\n---\nBody\n"
    _first_plugin(model)["references"] = [agent]
    with pytest.raises(ModelError, match="Invalid agent frontmatter"):
        _ = emit(Harness.CLAUDE, model, SOURCES)


def _refusal(
    harness: Harness, model: dict[str, object], sources: dict[str, bytes] = SOURCES
) -> str | None:
    try:
        _ = emit(harness, model, sources)
    except ModelError as error:
        return str(error)
    return None


def test_only_pi_refuses_a_hook_with_two_owners() -> None:
    model = _context_model()
    skill = tables(_first_plugin(model)["references"])[0]
    hook = _hook("scope", "Stop", "uv run --locked --script hooks/scope.py")
    other = _first_plugin(model) | {"name": "other", "references": [skill, hook]}
    model["plugins"] = [_first_plugin(model), other]
    assert {harness: _refusal(harness, model) for harness in Harness} == {
        Harness.CODEX: None,
        Harness.GITHUB_COPILOT: None,
        Harness.AMP: None,
        Harness.PI: "scope: Pi needs one owner for each hook",
        Harness.CLAUDE: None,
    }


# The paths of the MCP components of a plugin with MCP servers. Pi refuses the plugin.
MCP_COMPONENTS: dict[Harness, list[str]] = {
    Harness.CODEX: [".mcp.json"],
    Harness.GITHUB_COPILOT: [],
    Harness.AMP: [".mcp.json"],
    Harness.CLAUDE: [".mcp.json"],
}


def test_each_host_ships_or_omits_or_refuses_mcp_servers() -> None:
    model = _model()
    _first_plugin(model)["mcp"] = "source/plugins/kit/.mcp.json"
    refused = {harness for harness in Harness if _refusal(harness, model) is not None}
    assert refused == {Harness.PI}
    shipped: dict[Harness, list[str]] = {}
    for harness in set(Harness) - refused:
        document, _ = emit(harness, model, SOURCES)
        components = tables(_first_plugin(document)["components"])
        shipped[harness] = [str(c["path"]) for c in components if c["kind"] == "MCP"]
    assert shipped == MCP_COMPONENTS


ROOTED = 'uv run --locked --script "$PLUGIN_ROOT/hooks/guard.py"'
GUARD_COMMANDS: dict[Harness, str] = {
    Harness.CODEX: ROOTED,
    Harness.GITHUB_COPILOT: ROOTED,
    Harness.AMP: ROOTED,
    Harness.PI: "uv run --locked --script hooks/guard.py",
    Harness.CLAUDE: ROOTED,
}


@pytest.mark.parametrize("harness", Harness)
def test_each_host_gets_this_hook_command(harness: Harness) -> None:
    _, generated = emit(harness, _context_model(), SOURCES)
    document = json.loads(generated[f".xchg/{harness}/kit/hooks/guard.hooks.json"])
    assert document["hooks"]["PreToolUse"][0]["hooks"][0]["command"] == GUARD_COMMANDS[harness]


# The in-process modules that a plugin with hooks and instructions ships, in order.
RUNTIME_FILES: dict[Harness, list[str]] = {
    Harness.CODEX: [],
    Harness.GITHUB_COPILOT: [],
    Harness.AMP: ["hooks/instruction-context.mjs"],
    Harness.PI: ["hooks/pi-adapter.ts", "hooks/controls.ts", "hooks/instruction-context.mjs"],
    Harness.CLAUDE: [],
}


@pytest.mark.parametrize("harness", Harness)
def test_each_host_ships_this_hook_runtime(harness: Harness) -> None:
    document, _ = emit(harness, _context_model(), SOURCES)
    paths = [str(file["path"]) for file in tables(_first_plugin(document)["files"])]
    assert [path for path in paths if path.endswith((".ts", ".mjs"))] == RUNTIME_FILES[harness]


SCOUT = "---\nname: scout\ndescription: Example\ndelegation: read-only\n---\nBody\n"
SCOUT_TOML = (
    'name = "scout"\ndescription = "Example"\ndeveloper_instructions = "Body\\n"\n'
    "\n[features]\napps = false\n"
)
AUTHORED_SCOUT = "the authored file"


@dataclass(frozen=True)
class Component:
    """One entry of a plugin's `components`, with the text of its source."""

    kind: str
    path: str
    text: str


@dataclass(frozen=True)
class PlainFile:
    """One entry of a plugin's `files`, with the text of its source."""

    path: str
    text: str


# What a plugin gets for one agent with a role: its components, then its files, each in order.
DELEGATED_AGENT: dict[Harness, list[Component | PlainFile]] = {
    Harness.CODEX: [
        Component("AGENT", "agents/scout.agent.md", "Body\n"),
        PlainFile("agents/scout.agent.toml", SCOUT_TOML),
    ],
    Harness.GITHUB_COPILOT: [
        Component(
            "AGENT",
            "agents/scout.agent.md",
            "---\nname: scout\ndescription: Example\n---\nBody\n",
        ),
        PlainFile("agents/scout.agent.toml", SCOUT_TOML),
    ],
    Harness.AMP: [Component("AGENT", "agents/scout.agent.md", AUTHORED_SCOUT)],
    Harness.PI: [
        Component(
            "COMMAND",
            "prompts/slopsentral-scout.md",
            '---\ndescription: "Example"\n---\nBody\n\n$ARGUMENTS\n',
        ),
        PlainFile("agents/scout.agent.md", AUTHORED_SCOUT),
        PlainFile(
            "subagents/scout.md",
            '---\nname: scout\ndescription: "Example"\ntools: read, grep, find, ls\n'
            "acceptanceRole: read-only\nsystemPromptMode: append\nallowNestedSubagents: false\n"
            "---\nBody\n",
        ),
    ],
    Harness.CLAUDE: [
        Component(
            "AGENT",
            "agents/scout.md",
            '---\nname: scout\ndescription: "Example"\ntools: Read, Grep, Glob\n---\nBody\n',
        ),
    ],
}
# `_generated` adds these files for the whole plugin; no agent decision writes them.
PLUGIN_POLICY = {"AGENTS.md", "capabilities.json"}


@pytest.mark.parametrize("harness", Harness)
def test_each_host_gets_this_form_of_an_agent_with_a_role(harness: Harness) -> None:
    agent = _index_agent("scout", "delegation: read-only\n")
    assert agent["text"] == SCOUT
    model = _model()
    _first_plugin(model)["references"] = [agent]
    document, generated = emit(harness, model, SOURCES)
    plugin = _first_plugin(document)
    texts = {"source/agents/scout.agent.md": AUTHORED_SCOUT} | {
        source: data.decode() for source, data in generated.items()
    }
    found: list[Component | PlainFile] = [
        Component(str(entry["kind"]), str(entry["path"]), texts[str(entry["source"])])
        for entry in tables(plugin["components"])
    ]
    found += [
        PlainFile(str(entry["path"]), texts[str(entry["source"])])
        for entry in tables(plugin["files"])
        if entry["path"] not in PLUGIN_POLICY
    ]
    assert found == DELEGATED_AGENT[harness]


LISTED_SCOUT = (
    "---\nname: scout\ndescription: Example\ndelegation: read-only\nskills:\n  - s\n---\nBody\n"
)
LISTED_REVIEWER = "---\nname: scout\ndescription: Example\nskills:\n  - s\n---\nBody\n"
# The header of the agent file that each host gets for these two; None when the file has no header.
# Codex and Amp get a file that they do not register, so xchg reports the list as `DROPPED`.
LISTED: dict[Harness, tuple[str | None, str | None]] = {
    Harness.CODEX: (None, "name: scout\ndescription: Example\nskills:\n  - s"),
    Harness.GITHUB_COPILOT: (
        "name: scout\ndescription: Example\nskills:\n  - s",
        "name: scout\ndescription: Example\nskills:\n  - s",
    ),
    Harness.AMP: (
        "name: scout\ndescription: Example\ndelegation: read-only\nskills:\n  - s",
        "name: scout\ndescription: Example\nskills:\n  - s",
    ),
    Harness.PI: (
        'description: "Example"',
        "name: scout\ndescription: Example\nskills:\n  - s",
    ),
    Harness.CLAUDE: (
        'name: scout\ndescription: "Example"\ntools: Read, Grep, Glob\nskills:\n  - s',
        "name: scout\ndescription: Example\nskills:\n  - s",
    ),
}
# The `skills` of the component of each agent. A role gives Pi a `COMMAND`, which has no such field.
STATED: dict[Harness, tuple[list[str] | None, list[str] | None]] = {
    Harness.CODEX: (["s"], ["s"]),
    Harness.GITHUB_COPILOT: (["s"], ["s"]),
    Harness.AMP: (["s"], ["s"]),
    Harness.PI: (None, ["s"]),
    Harness.CLAUDE: (["s"], ["s"]),
}


def _preloading(text: str, *skills: str) -> dict[str, object]:
    """A plugin with one agent and these skills."""
    agent = _index_agent("scout", "") | {"text": text}
    named = [{"type": "SKILL", "name": s, "sourcePath": f"source/skills/{s}"} for s in skills]
    model = _model()
    _first_plugin(model)["references"] = [agent, *named]
    return model


def _implicit(*skills: str) -> dict[str, bytes]:
    facts = json.dumps(FACTS | {"invocation": "IMPLICIT"}).encode()
    return {f"source/skills/{skill}/skill.json": facts for skill in skills}


@pytest.mark.parametrize("harness", Harness)
def test_each_host_gets_this_form_of_a_preload_list(harness: Harness) -> None:
    headers: list[str | None] = []
    stated: list[object] = []
    for text in (LISTED_SCOUT, LISTED_REVIEWER):
        document, generated = emit(harness, _preloading(text, "s"), _implicit("s"))
        agent = tables(_first_plugin(document)["components"])[0]
        written = generated.get(str(agent["source"]), text.encode()).decode()
        header, fence, _ = written.removeprefix("---\n").partition("\n---\n")
        headers.append(header if fence else None)
        stated.append(agent.get("skills"))
        policies = [data.decode() for name, data in generated.items() if name != agent["source"]]
        assert [policy for policy in policies if "skills:" in policy or "skills =" in policy] == []
    assert (tuple(headers), tuple(stated)) == (LISTED[harness], STATED[harness])


@pytest.mark.parametrize("text", [LISTED_SCOUT, LISTED_REVIEWER], ids=["role", "no-role"])
@pytest.mark.parametrize("harness", Harness)
def test_no_host_gets_an_agent_whose_preload_its_plugin_cannot_hold(
    harness: Harness, text: str
) -> None:
    """Pi too: it has no `AGENT` component here, so xchg would not see the list."""
    absent = r"^kit: PRELOAD_NOT_COMPOSED: agent scout preloads s, which is no skill of plugin kit$"
    with pytest.raises(ModelError, match=absent):
        _ = emit(harness, _preloading(text, "other"), _implicit("other"))
    explicit = (
        r"^kit: PRELOAD_EXPLICIT_ONLY: agent scout of plugin kit preloads s, whose skill\.json"
    )
    with pytest.raises(ModelError, match=explicit):
        _ = emit(harness, _preloading(text, "s"), SOURCES)


# A list, the invocation of each skill of the plugin, and the name of the first problem.
RULE: list[tuple[list[str], dict[str, str], str | None]] = [
    ([], {}, None),
    (["a"], {"a": "IMPLICIT"}, None),
    (["b", "a"], {"a": "IMPLICIT", "b": "IMPLICIT", "c": "EXPLICIT_ONLY"}, None),
    (["a"], {}, "PRELOAD_NOT_COMPOSED"),
    (["a", "b"], {"a": "IMPLICIT"}, "PRELOAD_NOT_COMPOSED"),
    (["a", "a"], {"a": "IMPLICIT"}, "PRELOAD_REPEATED"),
    (["a"], {"a": "EXPLICIT_ONLY"}, "PRELOAD_EXPLICIT_ONLY"),
    (["a", "b"], {"a": "IMPLICIT", "b": "EXPLICIT_ONLY"}, "PRELOAD_EXPLICIT_ONLY"),
]
VALIDATOR = """
import { readFileSync } from 'node:fs';
import { preloadIssues } from './tools/agent-preloads.mjs';
const cases = JSON.parse(readFileSync(0, 'utf8'));
console.log(JSON.stringify(cases.map(([skills, composed]) =>
  preloadIssues('scout', skills, 'kit', new Map(Object.entries(composed)))[0] ?? null)));
"""


def test_the_validator_and_the_emitter_apply_one_preload_rule() -> None:
    """`tools/agent-preloads.mjs` states the rule; the emitter gives the same message."""
    result = subprocess.run(
        ("node", "--input-type=module", "--eval", VALIDATOR),
        cwd=ROOT,
        input=json.dumps([(skills, composed) for skills, composed, _ in RULE]),
        capture_output=True,
        text=True,
        check=True,
    )
    messages: list[str | None] = json.loads(result.stdout)
    for (skills, composed, code), message in zip(RULE, messages, strict=True):
        assert (None if message is None else message.partition(":")[0]) == code
        listed = "".join(f"  - {skill}\n" for skill in skills)
        text = "---\nname: scout\ndescription: Example\n" + (f"skills:\n{listed}" if listed else "")
        sources = {
            f"source/skills/{skill}/skill.json": json.dumps(
                FACTS | {"invocation": invocation}
            ).encode()
            for skill, invocation in composed.items()
        }
        model = _preloading(text + "---\nBody\n", *composed)
        refusal = _refusal(Harness.CLAUDE, model, sources)
        assert refusal == (None if message is None else f"kit: {message}")
