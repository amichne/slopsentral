"""The manifests that each host reads, by value, from a small source graph and the pinned xchg.

The manifest of a plugin states its `presentation`, and xchg writes it where a host shows it. No
other test holds these files, so a change of one is a change here.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import xchg_project
from source_admission import File, Frozen
from xchg_check import FindingKind, changed_findings, report_projection
from xchg_ir import Harness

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
LOOK: dict[str, object] = {
    "displayName": "CI Kit",
    "category": "Coding",
    "brandColor": "#2563EB",
    "defaultPrompts": ["Review this repo with CI Kit."],
    "privacyPolicy": "https://example.org/privacy",
    "termsOfService": "https://example.org/terms",
}
HOME = {"homepage": "https://example.org/kit"}
NAMED = SHARED | HOME | {"license": "UNLICENSED", "keywords": ["ci-kit", "kotlin"]}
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
            "author": {"name": "Owner", "email": "owner@example.org"},
            "skills": "./skills/",
            "interface": {
                "displayName": "CI Kit",
                "shortDescription": "Kit.",
                "longDescription": "Kit.",
                "developerName": "Owner",
                "category": "Coding",
                "capabilities": ["Interactive", "Write"],
                "websiteURL": "https://example.org/kit",
                "privacyPolicyURL": "https://example.org/privacy",
                "termsOfServiceURL": "https://example.org/terms",
                "brandColor": "#2563EB",
                "defaultPrompt": ["Review this repo with CI Kit."],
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
                }
            ],
        },
        ".github/plugin/ci-kit/plugin.json": NAMED
        | {
            "author": {"name": "Owner", "email": "owner@example.org"},
            "skills": "./skills",
        },
    },
    Harness.AMP: {
        ".amp/plugins/marketplace.json": {
            "name": "slopsentral",
            "plugins": [{"name": "ci-kit", "path": "ci-kit"}],
        },
        ".amp/plugins/ci-kit/package.json": {"type": "module", "version": "1.2.3"},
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
        | HOME
        | {"author": {"name": "Owner", "email": "owner@example.org"}, "license": "UNLICENSED"}
        | {"keywords": ["pi-package", "ci-kit", "kotlin"]}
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
            "metadata": {"description": "Market."},
            "plugins": [
                {
                    "name": "ci-kit",
                    "source": "./plugins/ci-kit",
                    "description": "Kit.",
                    "category": "Coding",
                }
            ],
        },
        "plugins/ci-kit/.claude-plugin/plugin.json": NAMED
        | {
            "author": {"name": "Owner", "email": "owner@example.org"},
            "displayName": "CI Kit",
        },
    },
}


def _model() -> dict[str, object]:
    return {
        "name": "slopsentral",
        "owner": {"name": "Owner", "email": "owner@example.org"},
        "description": "Market.",
        "sourceSha": "0" * 40,
        "generatedAt": "2026-11-30T00:00:00Z",
        "plugins": [
            SHARED
            | HOME
            | {
                "presentation": LOOK,
                "tags": ["kotlin"],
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
    frozen = Frozen(files, _model())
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


def _with_hook(run: xchg_project.Run, **extra: object) -> None:
    """Give the one plugin a hook whose binding has these fields beside the usual ones."""
    binding = {"event": "STOP", "payload": "SNAKE_CASE", "command": "true"} | extra
    hook: dict[str, object] = {"type": "HOOK", "name": "scope"}
    hook |= {"source": {"type": "LOCAL_SOURCE", "path": "./"}}
    hook |= {"bindings": {"type": "HOOK_BINDINGS", "schemaVersion": 3, "bindings": [binding]}}
    plugin = tables(run.frozen.model["plugins"])[0]
    reference = {"type": "HOOK", "name": "scope", "sourcePath": "source/hooks/scope.hook.json"}
    plugin["references"] = [*tables(plugin["references"]), reference | {"hook": hook}]


def test_a_hook_that_pi_does_not_run_changes_the_hook_findings(
    run: xchg_project.Run, tmp_path: Path
) -> None:
    _ = shutil.copytree(ROOT / "source/hooks/pi", run.workspace / "source/hooks/pi")
    _with_hook(run)
    found = report_projection(Harness.PI, run, xchg_project.Output(ROOT, tmp_path / "out"))
    (change,) = changed_findings({Harness.PI: found})[FindingKind.HOOK].values()
    assert [(new.code, new.subject) for new in change.unexpected] == [
        ("DROPPED", "hooks/scope.hooks.json")
    ]


@pytest.mark.parametrize(
    "field", [{"additionalContextLimit": 8192}, {"commandWindows": "true"}, {"matcher": "*"}]
)
def test_xchg_refuses_a_field_that_no_binding_has(
    field: dict[str, object], run: xchg_project.Run, tmp_path: Path
) -> None:
    """The source gate does not read the bindings as a schema, because xchg owns their shape."""
    _with_hook(run, **field)
    with pytest.raises(xchg_project.XchgError, match=next(iter(field))):
        _ = xchg_project.project(Harness.CODEX, run, xchg_project.Output(ROOT, tmp_path / "out"))


@pytest.mark.parametrize("look", [{"brandColor": "green"}, {"logo": "./logo.png"}, {"category": 1}])
def test_xchg_refuses_a_presentation_of_another_shape(
    look: dict[str, object], run: xchg_project.Run, tmp_path: Path
) -> None:
    """The source gate does not read the value as a schema, because xchg owns its shape."""
    tables(run.frozen.model["plugins"])[0]["presentation"] = LOOK | look
    with pytest.raises(xchg_project.XchgError, match=next(iter(look))):
        _ = xchg_project.project(Harness.CLAUDE, run, xchg_project.Output(ROOT, tmp_path / "out"))


@pytest.mark.parametrize(
    ("description", "short"),
    [("a" * 72, "a" * 72), ("a" * 68 + " bcde", "a" * 68 + "...")],
    ids=["fits", "cut"],
)
def test_codex_gets_a_long_description_whole_and_cut(
    description: str, short: str, run: xchg_project.Run, tmp_path: Path
) -> None:
    tables(run.frozen.model["plugins"])[0]["description"] = description
    _ = xchg_project.project(Harness.CODEX, run, xchg_project.Output(ROOT, tmp_path / "out"))
    manifest = tmp_path / "out/.agents/plugins/ci-kit/.codex-plugin/plugin.json"
    interface = table(json.loads(manifest.read_bytes())["interface"])
    assert (interface["shortDescription"], interface["longDescription"]) == (short, description)
