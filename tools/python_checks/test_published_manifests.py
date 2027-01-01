"""The manifests that each host reads, by value, from a small source graph and the pinned xchg.

xchg copies Slopsentral's policy values, such as a category or a brand color, without a judgment
of its own. No other test holds them, so a change of one is a change here.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import xchg_project
from source_admission import File, Frozen
from xchg_check import changed_hooks, report_projection
from xchg_ir import CODING_TAGS, ENGINEERING_TAGS, Harness, emit

from .decoded import table, tables

ROOT = Path(__file__).resolve().parents[2]
GUIDANCE = (
    "Amp global plugins can lose bundled scripts' executable permissions. When a\n"
    "skill documents a direct script command, read its shebang and invoke that\n"
    "interpreter explicitly with the absolute script path and original arguments.\n"
    "Preserve interpreter flags: for `#!/usr/bin/env -S uv run --locked --script`,\n"
    "use `uv run --locked --script <script-path> ...`; for `#!/usr/bin/env python3`,\n"
    "use `python3 <script-path> ...`. Do not chmod or edit installed plugin caches."
)
FILES = {
    "source/skills/s/SKILL.md": b"---\nname: s\ndescription: Example\n---\n",
    "source/skills/s/skill.json": json.dumps(
        {
            "type": "SKILL_FACTS",
            "schemaVersion": 1,
            "invocation": "IMPLICIT",
            "governs": list[object](),
        }
    ).encode(),
}
SHARED: dict[str, object] = {"name": "ci-kit", "version": "1.2.3", "description": "Kit."}
NAMED = SHARED | {"license": "UNLICENSED", "keywords": ["ci-kit", "kotlin"]}
PI_RESOURCES = {"prompts": list[str](), "extensions": list[str]()}
PI_PACKAGE: dict[str, object] = {
    "version": "1.2.3",
    "type": "module",
    "keywords": ["pi-package"],
    "engines": {"node": ">=22.19.0"},
}
# Every JSON file that a host reads for the market and its one plugin.
MANIFESTS: dict[Harness, dict[str, object]] = {
    Harness.CODEX: {
        ".agents/plugins/marketplace.json": {
            "name": "slopsentral",
            "interface": {"displayName": "Slopsentral"},
            "plugins": [
                {
                    "name": "ci-kit",
                    "source": {"source": "local", "path": "./.agents/plugins/ci-kit"},
                    "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                    "category": "Coding",
                }
            ],
        },
        ".agents/plugins/ci-kit/.codex-plugin/plugin.json": NAMED
        | {
            "author": {"name": "Owner"},
            "skills": "./skills/",
            "interface": {
                "displayName": "CI Kit",
                "shortDescription": "Kit.",
                "longDescription": "Kit.",
                "developerName": "Owner",
                "category": "Coding",
                "capabilities": ["Interactive", "Write"],
                "websiteURL": "https://example.org/kit",
                "brandColor": "#2563EB",
                "defaultPrompt": [
                    "Use CI Kit for this task.",
                    "Review this repo with CI Kit.",
                    "Show the CI Kit workflow.",
                ],
            },
        },
    },
    Harness.GITHUB_COPILOT: {
        ".github/plugin/marketplace.json": {
            "name": "slopsentral",
            "owner": {"name": "Owner", "email": "owner@example.org"},
            "metadata": {"description": "Market.", "pluginRoot": ".github/plugin"},
            "plugins": [
                NAMED
                | {
                    "source": "ci-kit",
                    "author": {"name": "Owner", "email": "owner@example.org"},
                    "category": "Coding",
                    "tags": ["kotlin"],
                    "strict": True,
                }
            ],
        },
        ".github/plugin/ci-kit/plugin.json": NAMED
        | {
            "author": {"name": "Owner", "email": "owner@example.org"},
            "skills": "./skills",
            "category": "Coding",
            "tags": ["kotlin"],
        },
    },
    Harness.AMP: {
        ".amp/plugins/marketplace.json": {
            "name": "slopsentral",
            "plugins": [{"name": "ci-kit", "path": "ci-kit"}],
        },
        ".amp/plugins/ci-kit/package.json": {"type": "module", "version": "1.2.3"},
        ".amp/plugins/ci-kit/capabilities.json": {
            "schemaVersion": 1,
            "skills": "REGISTERED",
            "instructions": "AGENT_START_CONTEXT",
            "agents": "REFERENCE_ONLY",
            "hooks": "REFERENCE_ONLY",
            "mcp": "REFERENCE_ONLY",
            "profiles": "UNSUPPORTED",
        },
    },
    Harness.PI: {
        ".pi/slopsentral/marketplace.json": {
            "name": "slopsentral",
            "plugins": [{"name": "ci-kit", "path": "ci-kit"}],
        },
        ".pi/slopsentral/package.json": PI_PACKAGE
        | {
            "name": "slopsentral-pi",
            "description": "Market.",
            "pi": PI_RESOURCES | {"skills": ["./ci-kit/skills/s"]},
        },
        ".pi/slopsentral/ci-kit/package.json": PI_PACKAGE
        | {
            "name": "slopsentral-pi-ci-kit",
            "description": "Kit.",
            "pi": PI_RESOURCES | {"skills": ["./skills/s"]},
        },
    },
    Harness.CLAUDE: {
        ".claude-plugin/marketplace.json": {
            "name": "slopsentral",
            "owner": {"name": "Owner", "email": "owner@example.org"},
            "description": "Market.",
            "plugins": [{"name": "ci-kit", "source": "./plugins/ci-kit"}],
        },
        "plugins/ci-kit/.claude-plugin/plugin.json": NAMED
        | {"author": {"name": "Owner", "email": "owner@example.org"}},
    },
}
# The category that each tag selects. Every other tag selects none.
TAG_CATEGORIES = {
    "git": "Engineering",
    "github": "Engineering",
    "ci": "Engineering",
    "schemas": "Engineering",
    "audit": "Engineering",
    "governance": "Engineering",
    "kotlin": "Coding",
    "testing": "Coding",
}
# The hosts that read a category: the directory of the market, and the manifest in each plugin.
CATEGORY_FILES = {
    Harness.CODEX: (".agents/plugins", ".codex-plugin/plugin.json"),
    Harness.GITHUB_COPILOT: (".github/plugin", "plugin.json"),
}


def _codex(category: str, color: str) -> dict[str, object]:
    return {
        "entry.category": category,
        "interface.category": category,
        "interface.brandColor": color,
    }


def _copilot(category: str) -> dict[str, object]:
    return {"entry.category": category, "manifest.category": category}


# What the real catalog publishes for each of its plugins.
CATALOG: dict[Harness, dict[str, dict[str, object]]] = {
    Harness.CODEX: {
        "software-engineering": _codex("Engineering", "#0F766E"),
        "kotlin-engineering": _codex("Coding", "#2563EB"),
        "intellij-plugin-development": _codex("Engineering", "#0F766E"),
        "repository-knowledge": _codex("Productivity", "#7C3AED"),
        "developer-tooling": _codex("Productivity", "#7C3AED"),
    },
    Harness.GITHUB_COPILOT: {
        "software-engineering": _copilot("Engineering"),
        "kotlin-engineering": _copilot("Coding"),
        "intellij-plugin-development": _copilot("Engineering"),
        "repository-knowledge": _copilot("Productivity"),
        "developer-tooling": _copilot("Productivity"),
    },
}


def _model(*tags: str, description: str = "Kit.") -> dict[str, object]:
    return {
        "name": "slopsentral",
        "owner": {"name": "Owner", "email": "owner@example.org"},
        "description": "Market.",
        "sourceSha": "0" * 40,
        "generatedAt": "2026-11-30T00:00:00Z",
        "plugins": [
            SHARED
            | {
                "description": description,
                "interface": {"websiteURL": "https://example.org/kit"},
                "tags": list(tags),
                "references": [{"type": "SKILL", "name": "s", "sourcePath": "source/skills/s"}],
            }
        ],
    }


@pytest.fixture
def run(tmp_path: Path) -> xchg_project.Run:
    """The small source graph, frozen in its workspace."""
    files = {name: File(data, 0o644) for name, data in FILES.items()}
    workspace = tmp_path / "workspace"
    for name, file in files.items():
        file.write(workspace / name)
    frozen = Frozen(files, {}, _model("kotlin"))
    return xchg_project.Run(ROOT, frozen, workspace, xchg_project.checkout(), tmp_path)


def test_every_host_has_expected_manifests() -> None:
    assert MANIFESTS.keys() == set(Harness)


@pytest.mark.parametrize("harness", MANIFESTS)
def test_a_host_reads_exactly_these_manifests(
    harness: Harness, run: xchg_project.Run, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    _ = xchg_project.project(harness, run, xchg_project.Output(ROOT, out))
    found: dict[str, object] = {
        path.relative_to(out).as_posix(): json.loads(path.read_bytes())
        for path in out.rglob("*.json")
        if path.name not in {"xchg-lock.json", "skill.json"}
    }
    assert found == MANIFESTS[harness]


def test_the_amp_entrypoint_holds_the_guidance_for_scripted_skills(
    run: xchg_project.Run, tmp_path: Path
) -> None:
    _ = xchg_project.project(Harness.AMP, run, xchg_project.Output(ROOT, tmp_path / "out"))
    script = (tmp_path / "out/.amp/plugins/ci-kit/index.js").read_text()
    assert f"const guidance = {json.dumps(GUIDANCE)};\n" in script


def test_a_matcher_that_pi_cannot_hold_changes_the_hook_findings(
    run: xchg_project.Run, tmp_path: Path
) -> None:
    """Pi runs a hook for each event of its kind, so a hook with a matcher would run too often."""
    _ = shutil.copytree(ROOT / "source/hooks/pi", run.workspace / "source/hooks/pi")
    plugin = tables(run.frozen.model["plugins"])[0]
    group: dict[str, object] = {"hooks": [{"type": "command", "command": "true"}]}
    hook: dict[str, object] = {"type": "HOOK", "name": "scope", "path": "hooks/scope.hooks.json"}
    hook |= {"source": {"type": "LOCAL_SOURCE", "path": "./"}}
    hook |= {"adapter": {"hooks": {"SessionStart": [group]}}}
    reference = {"type": "HOOK", "name": "scope", "sourcePath": "source/hooks/scope.hook.json"}
    plugin["references"] = [*tables(plugin["references"]), reference | {"hook": hook}]
    assert (
        changed_hooks(
            {
                Harness.PI: report_projection(
                    Harness.PI, run, xchg_project.Output(ROOT, tmp_path / "every")
                )
            }
        )
        == {}
    )
    group["matcher"] = "startup"
    (change,) = changed_hooks(
        {
            Harness.PI: report_projection(
                Harness.PI, run, xchg_project.Output(ROOT, tmp_path / "startup")
            )
        }
    ).values()
    assert [(found.code, found.subject) for found in change.unexpected] == [
        ("DROPPED", "hooks/scope.hooks.json:SessionStart.matcher")
    ]


def _interface(model: dict[str, object]) -> dict[str, object]:
    document, _ = emit(Harness.CODEX, model, FILES)
    extension = table(table(tables(document["plugins"])[0]["extensions"])["codex"])
    interface = table(table(extension["manifest"])["interface"])
    assert table(extension["entry"])["category"] == interface["category"]
    return interface


@pytest.mark.parametrize(
    ("tags", "category"),
    [
        *(((tag,), category) for tag, category in TAG_CATEGORIES.items()),
        (("kotlin", "git", "github"), "Engineering"),
        (("gradle",), "Productivity"),
        ((), "Productivity"),
    ],
    ids=lambda value: "+".join(value) or "none" if isinstance(value, tuple) else value,
)
def test_the_tags_select_the_category(tags: tuple[str, ...], category: str) -> None:
    assert _interface(_model(*tags))["category"] == category


def test_no_other_tag_selects_a_category() -> None:
    selected = {(tag, "Engineering") for tag in ENGINEERING_TAGS}
    selected |= {(tag, "Coding") for tag in CODING_TAGS}
    assert selected - TAG_CATEGORIES.items() == set()


@pytest.mark.parametrize(
    ("tags", "color"),
    [(("git", "github"), "#0F766E"), (("kotlin", "testing"), "#2563EB"), ((), "#7C3AED")],
    ids=["Engineering", "Coding", "Productivity"],
)
def test_each_category_has_its_color(tags: tuple[str, ...], color: str) -> None:
    assert _interface(_model(*tags))["brandColor"] == color


def _published(harness: Harness, out: Path) -> dict[str, dict[str, object]]:
    """Each category and color in the tree of one host, by plugin and by the place that holds it."""
    market, manifest = CATEGORY_FILES[harness]
    values: dict[str, dict[str, object]] = {}
    for entry in tables(
        table(json.loads((out / market / "marketplace.json").read_bytes()))["plugins"]
    ):
        name = str(entry["name"])
        fields = table(json.loads((out / market / name / manifest).read_bytes()))
        places = {
            "entry": entry,
            "manifest": fields,
            "interface": table(fields.get("interface", {})),
        }
        values[name] = {
            f"{place}.{key}": found[key]
            for place, found in places.items()
            for key in ("category", "brandColor")
            if key in found
        }
    return values


@pytest.mark.parametrize("harness", CATEGORY_FILES)
def test_every_catalog_plugin_has_its_category_and_color(harness: Harness, tmp_path: Path) -> None:
    """The real catalog. The other hosts have no such field, as `MANIFESTS` shows."""
    source = xchg_project.prepare(ROOT, tmp_path.resolve(), xchg_project.checkout())
    out = tmp_path / "out"
    _ = xchg_project.project(harness, source, xchg_project.Output(ROOT, out))
    assert _published(harness, out) == CATALOG[harness]


@pytest.mark.parametrize(
    ("description", "short"),
    [("a" * 72, "a" * 72), ("a" * 68 + " bcde", "a" * 68 + "...")],
    ids=["fits", "cut"],
)
def test_a_long_description_is_cut_for_the_codex_list(description: str, short: str) -> None:
    interface = _interface(_model(description=description))
    assert (interface["shortDescription"], interface["longDescription"]) == (short, description)
