"""The exchainge IR emitter reproduces Slopsentral's projection policy byte for byte."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.exchainge_ir import (
    ModelError,
    agent_toml,
    agents_index,
    emit,
    frontmatter,
    keywords,
    rewritten,
    title,
)

ROOT = Path(__file__).resolve().parents[2]
AGENT = "source/agents/schema-type-enforcer.agent.md"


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
    assert frontmatter(text) == {"name": "a", "description": "x: y", "model": "it's"}


def test_agent_toml_matches_the_published_codex_file() -> None:
    published = ROOT / ".agents/plugins/developer-tooling/agents/schema-type-enforcer.agent.toml"
    assert agent_toml(_agent()) == published.read_bytes()


def test_agents_index_lists_sections_by_source_path() -> None:
    plugin: dict[str, object] = {
        "name": "developer-tooling",
        "description": "Tools.",
        "references": [
            {"type": "SKILL", "name": "z", "sourcePath": "source/skills/z"},
            _agent(),
            {"type": "SKILL", "name": "a", "sourcePath": "source/skills/a"},
        ],
    }
    text = agents_index(plugin).decode()
    assert text.startswith("# Developer Tooling Plugin Instructions\n")
    assert text.index("## Agent Profile Primitives") < text.index("## Skill Primitives")
    assert text.index("`a`") < text.index("`z`")
    assert text.endswith("(source: `source/skills/z`)\n")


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


@pytest.mark.parametrize("harness", ["codex", "github-copilot", "amp", "pi", "claude"])
def test_every_harness_emits_composed_ir_with_provenance(harness: str) -> None:
    document, generated = emit(harness, _model())
    plugins = document["plugins"]
    assert isinstance(plugins, list)
    plugin = plugins[0]
    assert isinstance(plugin, dict)
    assert document["provenance"] == {
        "sourceDigest": "0" * 40,
        "generatedAt": "2026-11-30T00:00:00Z",
    }
    assert plugin["source"] == {"type": "COMPOSED"}
    assert all(name.startswith(f".exchainge/{harness}/kit/") for name in generated)
    assert json.loads(json.dumps(document)) == document


def test_an_unknown_harness_is_rejected() -> None:
    with pytest.raises(ModelError):
        _ = emit("vscode", _model())
