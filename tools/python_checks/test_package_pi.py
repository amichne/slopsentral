from __future__ import annotations

import hashlib
import json
import tarfile
from typing import TYPE_CHECKING, Literal

import pytest

from tools.package_pi import Code, Packed, Rejected, package

if TYPE_CHECKING:
    from pathlib import Path


def legacy_fixture(root: Path) -> Path:
    root.mkdir()
    manifest = {
        "name": "slopsentral-pi",
        "version": "0.1.0",
        "peerDependencies": {"@earendil-works/pi-coding-agent": "*", "@earendil-works/pi-tui": "*"},
    }
    _ = (root / "package.json").write_text(json.dumps(manifest))
    for name in [
        "profiles.json",
        "marketplace-lock.json",
        "extensions/slopsentral.ts",
        "extensions/runtime.ts",
        "capabilities.json",
        "schemas/settings.schema.json",
        "schemas/capabilities.schema.json",
        "schemas/scope-assessment.schema.json",
        "extensions/settings.ts",
        "extensions/skills.ts",
        "extensions/control.ts",
        "extensions/journal.ts",
        "extensions/coordinator.ts",
        "extensions/menu.ts",
        "hooks/gate.py",
        "hooks/gate.py.lock",
        ".mcp.json",
    ]:
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        _ = file.write_bytes(("payload " + name).encode())
    (root / "hooks/gate.py").chmod(0o755)
    return root


def content_fixture(root: Path) -> Path:
    root.mkdir()
    _ = (root / "package.json").write_text(
        json.dumps(
            {
                "name": "slopsentral-pi",
                "version": "0.1.0",
                "pi": {"skills": ["./owner/skills/example"]},
            }
        )
    )
    skill = root / "owner/skills/example/SKILL.md"
    skill.parent.mkdir(parents=True)
    _ = skill.write_text("---\nname: example\ndescription: Example skill.\n---\nUse the example.\n")
    for name in ["marketplace.json", "marketplace-lock.json"]:
        _ = (root / name).write_text("{}")
    _ = (root / "AGENTS.md").write_text("")
    _ = (root / "profile-inventory.json").write_text(
        json.dumps(
            {
                "type": "PI_CONTENT_PROFILE",
                "schemaVersion": 1,
                "profile": "fixture",
                "invocation": "either",
                "instructionFile": "AGENTS.md",
                "skills": [
                    {
                        "name": "example",
                        "path": "owner/skills/example",
                        "sha256": "sha256:"
                        + hashlib.sha256(b"SKILL.md\0" + skill.read_bytes() + b"\0").hexdigest(),
                    }
                ],
                "instructions": [],
            }
        )
    )
    return root


def fixture(root: Path) -> Path:
    result = content_fixture(root)
    (result / "owner/skills/example/SKILL.md").chmod(0o755)
    return result


def test_retired_complete_runtime_never_produces_an_archive(tmp_path: Path) -> None:
    root = legacy_fixture(tmp_path / "package")
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def test_content_package_needs_no_runtime_peer_or_extension(tmp_path: Path) -> None:
    root = content_fixture(tmp_path / "package")
    assert isinstance(package(root, tmp_path / "output"), Packed)


@pytest.mark.parametrize(
    "mutation", ["extension", "profiles", "peer", "missing-skill", "missing-inventory", "escape"]
)
def test_content_package_rejects_runtime_and_incomplete_selection(
    tmp_path: Path,
    mutation: Literal[
        "extension", "profiles", "peer", "missing-skill", "missing-inventory", "escape"
    ],
) -> None:
    root = content_fixture(tmp_path / "package")
    manifest = json.loads((root / "package.json").read_text())
    match mutation:
        case "extension":
            manifest["pi"]["extensions"] = ["./extension.ts"]
        case "profiles":
            _ = (root / "profiles.json").write_text("{}")
        case "peer":
            manifest["peerDependencies"] = {"@earendil-works/pi-coding-agent": "*"}
        case "missing-skill":
            (root / "owner/skills/example/SKILL.md").unlink()
        case "missing-inventory":
            (root / "profile-inventory.json").unlink()
        case "escape":
            manifest["pi"]["skills"] = ["../example"]
    _ = (root / "package.json").write_text(json.dumps(manifest))
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize(
    "name",
    [
        "capabilities.json",
        "extensions/control.ts",
        "extensions/skills.ts",
        "schemas/settings.schema.json",
    ],
)
def test_incomplete_capability_runtime_never_produces_an_archive(tmp_path: Path, name: str) -> None:
    root = legacy_fixture(tmp_path / "package")
    (root / name).unlink()
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def test_archive_keeps_payload_modes_and_repeats_exactly(tmp_path: Path) -> None:
    root = fixture(tmp_path / "package")
    first = package(root, tmp_path / "first")
    assert isinstance(first, Packed)
    with tarfile.open(first.archive) as packed:
        expected = {
            "package/" + file.relative_to(root).as_posix(): file
            for file in root.rglob("*")
            if file.is_file()
        }
        assert set(packed.getnames()) == set(expected)
        for member in packed.getmembers():
            payload = packed.extractfile(member)
            assert payload is not None
            assert payload.read() == expected[member.name].read_bytes()
            assert member.mode == expected[member.name].stat().st_mode & 0o777
    assert first.sha256 == hashlib.sha256(first.archive.read_bytes()).hexdigest()
    assert (
        tmp_path / "first/SHA256SUMS"
    ).read_text() == f"{first.sha256}  slopsentral-pi-0.1.0.tgz\n"
    second = package(root, tmp_path / "second")
    assert isinstance(second, Packed)
    assert first.archive.read_bytes() == second.archive.read_bytes()
    assert package(root, tmp_path / "first") == Rejected(Code.IO_FAILED)


@pytest.mark.parametrize(
    "extra",
    [
        {"scripts": {"prepare": "unsafe"}},
        {"dependencies": {"unsafe": "*"}},
        {"version": "../unsafe"},
    ],
)
def test_no_archive_exists_for_an_unsafe_manifest(tmp_path: Path, extra: dict[str, object]) -> None:
    root = fixture(tmp_path / "package")
    manifest = json.loads((root / "package.json").read_text())
    _ = (root / "package.json").write_text(json.dumps({**manifest, **extra}))
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize("name", [".git", "node_modules", ".pytest_cache", ".ruff_cache"])
def test_generated_consumers_exclude_local_state(tmp_path: Path, name: str) -> None:
    root = fixture(tmp_path / "package")
    (root / name).mkdir()
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def test_symlinks_and_missing_payloads_are_rejected(tmp_path: Path) -> None:
    root = fixture(tmp_path / "package")
    link = root / "linked"
    link.symlink_to(root / "profile-inventory.json")
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    link.unlink()
    (root / "profile-inventory.json").unlink()
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)


def test_ci_version_is_in_the_archive_without_a_source_edit(tmp_path: Path) -> None:
    root = fixture(tmp_path / "package")
    before = (root / "package.json").read_bytes()
    result = package(root, tmp_path / "output", version="0.1.123")
    assert isinstance(result, Packed)
    assert result.version == "0.1.123"
    assert result.archive.name == "slopsentral-pi-0.1.123.tgz"
    with tarfile.open(result.archive) as packed:
        manifest = packed.extractfile("package/package.json")
        assert manifest is not None
        assert json.loads(manifest.read())["version"] == "0.1.123"
    assert (root / "package.json").read_bytes() == before


@pytest.mark.parametrize("version", ["../escape", "0.1.1\ninjected=value", "0.1.-1"])
def test_ci_version_rejects_paths_and_output_injection(tmp_path: Path, version: str) -> None:
    root = fixture(tmp_path / "package")
    assert package(root, tmp_path / "output", version=version) == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize("field", ["profile", "instructionFile", "instructions"])
def test_content_inventory_requires_the_complete_contract(tmp_path: Path, field: str) -> None:
    root = content_fixture(tmp_path / "package")
    inventory = json.loads((root / "profile-inventory.json").read_text())
    del inventory[field]
    _ = (root / "profile-inventory.json").write_text(json.dumps(inventory))
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("schemaVersion", True),
        ("profile", "../invalid"),
        ("instructionFile", "other.md"),
        ("unknown", "field"),
    ],
)
def test_content_inventory_rejects_invalid_or_unknown_fields(
    tmp_path: Path,
    field: str,
    value: object,
) -> None:
    root = content_fixture(tmp_path / "package")
    inventory = json.loads((root / "profile-inventory.json").read_text())
    inventory[field] = value
    _ = (root / "profile-inventory.json").write_text(json.dumps(inventory))
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("sha256", "sha256:" + "0" * 64),
        ("name", "wrong-identity"),
        ("unknown", "field"),
    ],
)
def test_content_inventory_preserves_selected_skill_identity_and_digest(
    tmp_path: Path,
    field: str,
    value: str,
) -> None:
    root = content_fixture(tmp_path / "package")
    inventory = json.loads((root / "profile-inventory.json").read_text())
    inventory["skills"][0][field] = value
    _ = (root / "profile-inventory.json").write_text(json.dumps(inventory))
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def test_content_archive_rejects_unrecorded_instruction_text(tmp_path: Path) -> None:
    root = content_fixture(tmp_path / "package")
    _ = (root / "AGENTS.md").write_text("Unrecorded instruction.\n")
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize(
    "file",
    [
        "unselected/skills/rogue/SKILL.md",
        "owner/other.py",
        "owner/instructions/rogue.md",
    ],
)
def test_content_archive_rejects_files_outside_declared_selection(
    tmp_path: Path, file: str
) -> None:
    root = content_fixture(tmp_path / "package")
    extra = root / file
    extra.parent.mkdir(parents=True, exist_ok=True)
    _ = extra.write_text("Unselected payload.\n")
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def add_content_instruction(root: Path, name: str, text: str) -> None:
    instruction = root / "owner" / "instructions" / (name + ".md")
    instruction.parent.mkdir(parents=True, exist_ok=True)
    _ = instruction.write_text(text)
    inventory = json.loads((root / "profile-inventory.json").read_text())
    inventory["instructions"].append(
        {
            "name": name,
            "path": instruction.relative_to(root).as_posix(),
            "sha256": "sha256:" + hashlib.sha256(instruction.read_bytes()).hexdigest(),
        }
    )
    _ = (root / "profile-inventory.json").write_text(json.dumps(inventory))
    instructions: list[dict[str, str]] = inventory["instructions"]
    _ = (root / "AGENTS.md").write_text(
        "\n".join((root / item["path"]).read_text() for item in instructions)
    )


def test_content_archive_preserves_declared_instruction_order_and_bytes(tmp_path: Path) -> None:
    root = content_fixture(tmp_path / "package")
    add_content_instruction(root, "first", "First instruction.\n")
    add_content_instruction(root, "second", "Second instruction.\n")
    assert isinstance(package(root, tmp_path / "accepted"), Packed)
    inventory = json.loads((root / "profile-inventory.json").read_text())
    inventory["instructions"].reverse()
    _ = (root / "profile-inventory.json").write_text(json.dumps(inventory))
    assert package(root, tmp_path / "rejected") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "rejected").exists()


def test_content_archive_rejects_changed_instruction_payload(tmp_path: Path) -> None:
    root = content_fixture(tmp_path / "package")
    add_content_instruction(root, "checked", "Checked instruction.\n")
    _ = (root / "owner/instructions/checked.md").write_text("Changed instruction.\n")
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def native_fixture(root: Path) -> Path:
    _ = content_fixture(root)
    (root / "profile-inventory.json").unlink()
    _ = (root / "owner/native.ts").write_text("export default function (pi) {}\n")
    (root / "owner/prompts").mkdir()
    _ = (root / "owner/prompts/slopsentral-review.md").write_text("Review the change.\n")
    _ = (root / "package.json").write_text(
        json.dumps(
            {
                "name": "slopsentral-pi",
                "version": "0.1.0",
                "pi": {
                    "skills": ["./owner/skills/example"],
                    "prompts": ["./owner/prompts/slopsentral-review.md"],
                    "extensions": ["./owner/native.ts"],
                },
            }
        )
    )
    _ = (root / "native-inventory.json").write_text(
        json.dumps(
            {
                "type": "PI_PLUGIN_PACKAGE",
                "schemaVersion": 1,
                "files": {
                    file.relative_to(root).as_posix(): "sha256:"
                    + hashlib.sha256(file.read_bytes()).hexdigest()
                    for file in root.rglob("*")
                    if file.is_file()
                },
            }
        )
    )
    return root


def test_native_plugin_archive_keeps_exact_bytes_and_reseals_version(tmp_path: Path) -> None:
    root = native_fixture(tmp_path / "package")
    result = package(root, tmp_path / "output", version="4.0.3")
    assert isinstance(result, Packed)
    extracted = tmp_path / "extracted"
    with tarfile.open(result.archive) as archive:
        archive.extractall(extracted, filter="data")
    assert isinstance(package(extracted / "package", tmp_path / "repacked"), Packed)
    assert (extracted / "package/owner/native.ts").read_bytes() == (
        root / "owner/native.ts"
    ).read_bytes()


@pytest.mark.parametrize("mutation", ["changed-adapter", "missing-prompt", "unlisted-file"])
def test_native_inventory_rejects_damaged_or_unlisted_payload(
    tmp_path: Path, mutation: str
) -> None:
    root = native_fixture(tmp_path / "package")
    if mutation == "changed-adapter":
        _ = (root / "owner/native.ts").write_text("changed")
    elif mutation == "missing-prompt":
        (root / "owner/prompts/slopsentral-review.md").unlink()
    else:
        _ = (root / "extra.ts").write_text("unlisted")
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize(
    "roots",
    [["../outside"], ["./other/subagents"], ["./owner/subagents"] * 2, []],
)
def test_registration_must_match_inventoried_child_directories(
    tmp_path: Path, roots: list[str]
) -> None:
    root = native_fixture(tmp_path / "package")
    profile = root / "owner/subagents/example.md"
    profile.parent.mkdir()
    _ = profile.write_text("Read only.\n")
    manifest = root / "package.json"
    inventory = root / "native-inventory.json"

    def register(paths: list[str]) -> None:
        value = json.loads(manifest.read_text())
        value["pi-subagents"] = {"agents": paths}
        _ = manifest.write_text(json.dumps(value))
        records = json.loads(inventory.read_text())
        for file in (profile, manifest):
            records["files"][file.relative_to(root).as_posix()] = (
                "sha256:" + hashlib.sha256(file.read_bytes()).hexdigest()
            )
        _ = inventory.write_text(json.dumps(records))

    register(["./owner/subagents"])
    assert isinstance(package(root, tmp_path / "valid"), Packed)
    register(roots)
    assert package(root, tmp_path / "invalid") == Rejected(Code.INVALID_PACKAGE)
