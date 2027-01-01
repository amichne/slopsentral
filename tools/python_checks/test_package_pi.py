from __future__ import annotations

import hashlib
import json
import tarfile
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pytest
import xchg_project

from tools.package_pi import MAX_JSON_DEPTH, Code, Packed, Rejected, package, read_json

if TYPE_CHECKING:
    from collections.abc import Callable

ROOT = Path(__file__).resolve().parents[2]
AUTHORED = ("AGENTS.md", "marketplace-lock.json", "native-inventory.json")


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


def seal(root: Path) -> None:
    """Record the present payload, so that a rejection names another cause than the inventory."""
    inventory = root / "native-inventory.json"
    inventory.unlink(missing_ok=True)
    files = {
        file.relative_to(root).as_posix(): "sha256:" + hashlib.sha256(file.read_bytes()).hexdigest()
        for file in root.rglob("*")
        if file.is_file()
    }
    value = {"type": "PI_PLUGIN_PACKAGE", "schemaVersion": 1, "files": files}
    _ = inventory.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def native_fixture(root: Path) -> Path:
    root.mkdir()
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
    skill = root / "owner/skills/example/SKILL.md"
    skill.parent.mkdir(parents=True)
    _ = skill.write_text("---\nname: example\ndescription: Example skill.\n---\nUse the example.\n")
    _ = (root / "owner/native.ts").write_text("export default function (pi) {}\n")
    (root / "owner/prompts").mkdir()
    _ = (root / "owner/prompts/slopsentral-review.md").write_text("Review the change.\n")
    for name in ["marketplace.json", "marketplace-lock.json"]:
        _ = (root / name).write_text("{}")
    _ = (root / "AGENTS.md").write_text("")
    seal(root)
    return root


def fixture(root: Path) -> Path:
    result = native_fixture(root)
    (result / "owner/skills/example/SKILL.md").chmod(0o755)
    return result


def xchg_fixture(root: Path) -> Path:
    """The native package as xchg writes it: its own lock, and no file that the packager writes."""
    result = native_fixture(root)
    for name in AUTHORED:
        (result / name).unlink()
    (result / "owner/skills/example/SKILL.md").chmod(0o755)
    _ = (result / "marketplace.json").write_text(
        json.dumps({"name": "slopsentral", "plugins": [{"name": "owner", "path": "owner"}]})
    )
    write_lock(result, plugin_record(result))
    return result


def plugin_record(root: Path) -> dict[str, object]:
    """What xchg locks for the one plugin of the fixture."""
    plugin = root / "owner"
    files = {
        file.relative_to(plugin).as_posix(): file for file in plugin.rglob("*") if file.is_file()
    }
    return {
        "name": "owner",
        "path": ".pi/slopsentral/owner",
        "files": {
            name: "sha256:" + hashlib.sha256(file.read_bytes()).hexdigest()
            for name, file in sorted(files.items())
        },
        "executables": sorted(name for name, file in files.items() if file.stat().st_mode & 0o111),
        "sources": {"skills/example": "source/skills/example"},
    }


def write_lock(root: Path, *plugins: object, **changes: object) -> None:
    lock: dict[str, object] = {
        "type": "XCHG_LOCK",
        "schemaVersion": 1,
        "host": "pi",
        "marketplace": "slopsentral",
        "provenance": {"sourceDigest": "a" * 40, "generatedAt": "2026-10-10T00:00:00Z"},
        "plugins": list(plugins),
    }
    _ = (root / "xchg-lock.json").write_text(json.dumps(lock | changes))


def extracted(packed: Packed, destination: Path) -> Path:
    with tarfile.open(packed.archive) as archive:
        archive.extractall(destination, filter="data")
    return destination / "package"


def payloads(root: Path) -> dict[str, bytes]:
    return {
        file.relative_to(root).as_posix(): file.read_bytes()
        for file in root.rglob("*")
        if file.is_file()
    }


def assert_archive_binds(tree: Path, packed: Packed, destination: Path) -> None:
    """The archive of an xchg tree: its payload, plus the three root files setup requires."""
    archive = payloads(extracted(packed, destination))
    payload = payloads(tree)
    del payload["xchg-lock.json"]
    assert {name: archive[name] for name in archive if name not in AUTHORED} == payload
    assert archive["AGENTS.md"] == b""
    assert json.loads(archive["marketplace-lock.json"]) == {}
    inventory = json.loads(archive.pop("native-inventory.json"))
    assert inventory == {
        "type": "PI_PLUGIN_PACKAGE",
        "schemaVersion": 1,
        "files": {
            name: "sha256:" + hashlib.sha256(data).hexdigest() for name, data in archive.items()
        },
    }


def test_xchg_tree_gains_the_root_files_that_setup_requires(tmp_path: Path) -> None:
    root = xchg_fixture(tmp_path / "package")
    result = package(root, tmp_path / "output")
    assert isinstance(result, Packed)
    assert_archive_binds(root, result, tmp_path / "extracted")


def test_projected_xchg_tree_becomes_a_package(tmp_path: Path) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    run = xchg_project.prepare(ROOT, scratch, xchg_project.checkout())
    _ = xchg_project.project("pi", run, tmp_path / "projected")
    root = tmp_path / "projected/.pi/slopsentral"
    result = package(root, tmp_path / "output")
    assert isinstance(result, Packed)
    assert_archive_binds(root, result, tmp_path / "extracted")


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("native-inventory.json", "{}"),
        ("AGENTS.md", "Unrecorded instruction.\n"),
        ("marketplace-lock.json", "{}"),
    ],
)
def test_xchg_tree_rejects_a_root_file_that_disagrees(tmp_path: Path, name: str, text: str) -> None:
    root = xchg_fixture(tmp_path / "package")
    _ = (root / name).write_text(text)
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def change_file(root: Path) -> None:
    _ = (root / "owner/native.ts").write_text("export default function (pi) { pi.changed }\n")


def delete_file(root: Path) -> None:
    """Delete a file that the manifest does not select, so that only the lock can notice."""
    (root / "owner/reference.md").unlink()


def add_plugin_file(root: Path) -> None:
    _ = (root / "owner/extra.md").write_text("Unrecorded.\n")


def add_root_file(root: Path) -> None:
    _ = (root / "extra.md").write_text("Unrecorded.\n")


def add_plugin(root: Path) -> None:
    (root / "other").mkdir()
    _ = (root / "other/native.ts").write_text("export default function (pi) {}\n")


def drop_executable_bit(root: Path) -> None:
    (root / "owner/skills/example/SKILL.md").chmod(0o644)


def add_executable_bit(root: Path) -> None:
    (root / "owner/native.ts").chmod(0o755)


def change_catalog_plugin(root: Path) -> None:
    _ = (root / "marketplace.json").write_text('{"name": "slopsentral", "plugins": []}')


def change_catalog_name(root: Path) -> None:
    file = root / "marketplace.json"
    _ = file.write_text(file.read_text().replace('"slopsentral"', '"other"'))


@pytest.mark.parametrize(
    "change",
    [
        change_file,
        delete_file,
        add_plugin_file,
        add_root_file,
        add_plugin,
        drop_executable_bit,
        add_executable_bit,
        change_catalog_plugin,
        change_catalog_name,
    ],
)
def test_xchg_tree_that_changed_after_projection_is_rejected(
    tmp_path: Path, change: Callable[[Path], None]
) -> None:
    root = xchg_fixture(tmp_path / "package")
    _ = (root / "owner/reference.md").write_text("Reference.\n")
    write_lock(root, plugin_record(root))
    assert isinstance(package(root, tmp_path / "unchanged"), Packed)
    change(root)
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"type": "OTHER"}, id="type"),
        pytest.param({"schemaVersion": 2}, id="version"),
        pytest.param({"schemaVersion": True}, id="boolean-version"),
        pytest.param({"schemaVersion": 1.0}, id="decimal-version"),
        pytest.param({"host": "codex"}, id="host"),
        pytest.param({"marketplace": None}, id="marketplace"),
        pytest.param({"plugins": {}}, id="plugins-object"),
        pytest.param({"plugins": []}, id="no-plugins"),
        pytest.param({"plugins": ["owner"]}, id="text-plugin"),
    ],
)
def test_xchg_tree_rejects_another_lock(tmp_path: Path, change: dict[str, object]) -> None:
    root = xchg_fixture(tmp_path / "package")
    write_lock(root, plugin_record(root), **change)
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"name": 1}, id="name"),
        pytest.param({"path": "owner"}, id="path"),
        pytest.param({"path": ".pi/slopsentral/other"}, id="path-of-another-plugin"),
        pytest.param({"files": []}, id="files-list"),
        pytest.param({"files": {"native.ts": 1}}, id="number-digest"),
        pytest.param({"executables": None}, id="executables"),
        pytest.param({"executables": [1]}, id="number-executable"),
        pytest.param({"executables": ["absent"]}, id="absent-executable"),
    ],
)
def test_xchg_tree_rejects_a_malformed_plugin_record(
    tmp_path: Path, change: dict[str, object]
) -> None:
    root = xchg_fixture(tmp_path / "package")
    write_lock(root, plugin_record(root) | change)
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)


def test_xchg_tree_rejects_a_plugin_that_its_lock_records_twice(tmp_path: Path) -> None:
    root = xchg_fixture(tmp_path / "package")
    write_lock(root, plugin_record(root), plugin_record(root))
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)


# JSON that Python refuses without a `JSONDecodeError`.
LONG_INTEGER = b'{"schemaVersion": 1' + b"0" * 5_000 + b"}"
DEEP_NESTING = b"[" * 200_000 + b"]" * 200_000


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"[]",
        b'{"type": "\xff"}',
        b'{"type": "XCHG_LOCK"}',
        pytest.param(LONG_INTEGER, id="long-integer"),
        pytest.param(DEEP_NESTING, id="deep-nesting"),
    ],
)
def test_xchg_tree_rejects_an_unreadable_lock(tmp_path: Path, data: bytes) -> None:
    root = xchg_fixture(tmp_path / "package")
    _ = (root / "xchg-lock.json").write_bytes(data)
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)


# `json.loads` accepts this nesting, and `json.dumps` with an indent raises a `RecursionError`.
PARSED_NESTING = "[" * 2_000 + "]" * 2_000


def add_nested_field(file: Path) -> None:
    """Add one field to the JSON object of a file as text, which needs no encoder."""
    text = file.read_text().rstrip().removesuffix("}").rstrip()
    _ = file.write_text(f'{text}, "extra": {PARSED_NESTING}}}')
    assert "extra" in json.loads(file.read_text())


def test_native_tree_rejects_an_inventory_nested_too_deep_to_write(tmp_path: Path) -> None:
    root = native_fixture(tmp_path / "package")
    add_nested_field(root / "native-inventory.json")
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def test_xchg_tree_rejects_a_manifest_nested_too_deep_to_write(tmp_path: Path) -> None:
    root = xchg_fixture(tmp_path / "package")
    add_nested_field(root / "package.json")
    assert package(root, tmp_path / "output", version="9.9.9") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize(
    ("opening", "closing"),
    [pytest.param("[", "]", id="lists"), pytest.param('{"a": ', "}", id="objects")],
)
def test_json_is_read_up_to_the_depth_limit(opening: str, closing: str) -> None:
    def nested(depth: int) -> bytes:
        return (opening * depth + "1" + closing * depth).encode()

    assert not isinstance(read_json(nested(MAX_JSON_DEPTH)), Rejected)
    assert read_json(nested(MAX_JSON_DEPTH + 1)) == Rejected(Code.INVALID_PACKAGE)


def test_an_output_path_that_python_refuses_is_not_a_package_defect(tmp_path: Path) -> None:
    """Only a JSON read makes a `ValueError` a rejection. This one comes from the output step."""
    root = xchg_fixture(tmp_path / "package")
    with pytest.raises(ValueError, match="null"):
        _ = package(root, tmp_path / "out\0put")


@pytest.mark.parametrize(
    "plugins",
    [
        pytest.param({}, id="object"),
        pytest.param(["owner"], id="text-entry"),
        pytest.param([{"name": [], "path": []}], id="list-name"),
        pytest.param([{"name": "owner", "path": "other"}], id="another-path"),
        pytest.param([{"name": "owner", "path": "owner"}] * 2, id="repeated"),
    ],
)
def test_xchg_tree_rejects_a_malformed_catalog(tmp_path: Path, plugins: object) -> None:
    root = xchg_fixture(tmp_path / "package")
    catalog = {"name": "slopsentral", "plugins": plugins}
    _ = (root / "marketplace.json").write_text(json.dumps(catalog))
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)


@pytest.mark.parametrize("name", AUTHORED)
def test_native_tree_requires_each_root_file(tmp_path: Path, name: str) -> None:
    root = native_fixture(tmp_path / "package")
    (root / name).unlink()
    if name != "native-inventory.json":
        seal(root)
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def test_archive_of_a_native_tree_keeps_its_recorded_lock(tmp_path: Path) -> None:
    root = native_fixture(tmp_path / "package")
    _ = (root / "marketplace-lock.json").write_text('{"sourceSha": "recorded"}')
    seal(root)
    result = package(root, tmp_path / "output")
    assert isinstance(result, Packed)
    archive = extracted(result, tmp_path / "extracted")
    assert (archive / "marketplace-lock.json").read_text() == '{"sourceSha": "recorded"}'


def test_retired_complete_runtime_never_produces_an_archive(tmp_path: Path) -> None:
    root = legacy_fixture(tmp_path / "package")
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def test_native_package_needs_no_runtime_peer_prompt_or_extension(tmp_path: Path) -> None:
    root = native_fixture(tmp_path / "package")
    manifest = json.loads((root / "package.json").read_text())
    manifest["pi"] |= {"prompts": [], "extensions": []}
    _ = (root / "package.json").write_text(json.dumps(manifest))
    seal(root)
    assert isinstance(package(root, tmp_path / "output"), Packed)


@pytest.mark.parametrize(
    "mutation", ["extension", "peer", "missing-skill", "repeated-skill", "no-skills", "escape"]
)
def test_native_package_rejects_runtime_and_incomplete_selection(
    tmp_path: Path,
    mutation: Literal[
        "extension", "peer", "missing-skill", "repeated-skill", "no-skills", "escape"
    ],
) -> None:
    root = native_fixture(tmp_path / "package")
    manifest = json.loads((root / "package.json").read_text())
    match mutation:
        case "extension":
            _ = (root / "extension.ts").write_text("export default function (pi) {}\n")
            manifest["pi"]["extensions"] = ["./extension.ts"]
        case "peer":
            manifest["peerDependencies"] = {"@earendil-works/pi-coding-agent": "*"}
        case "missing-skill":
            (root / "owner/skills/example/SKILL.md").unlink()
        case "repeated-skill":
            other = root / "other/skills/example/SKILL.md"
            other.parent.mkdir(parents=True)
            _ = other.write_text("---\nname: example\ndescription: Other.\n---\nOther.\n")
            manifest["pi"]["skills"].append("./other/skills/example")
        case "no-skills":
            manifest["pi"]["skills"] = []
        case "escape":
            manifest["pi"]["skills"] = ["../example"]
    _ = (root / "package.json").write_text(json.dumps(manifest))
    seal(root)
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
    # The packager writes these files with a fixed mode, and the umask must not decide the expectation.
    for name in AUTHORED:
        (root / name).chmod(0o644)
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
        for name in AUTHORED:
            assert packed.getmember("package/" + name).mode == 0o644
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
    seal(root)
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
    link.symlink_to(root / "native-inventory.json")
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    link.unlink()
    (root / "native-inventory.json").unlink()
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


@pytest.mark.parametrize("field", ["type", "schemaVersion", "files"])
def test_native_inventory_requires_the_complete_contract(tmp_path: Path, field: str) -> None:
    root = native_fixture(tmp_path / "package")
    inventory = json.loads((root / "native-inventory.json").read_text())
    del inventory[field]
    _ = (root / "native-inventory.json").write_text(json.dumps(inventory))
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("type", "OTHER_PACKAGE"),
        ("schemaVersion", True),
        ("schemaVersion", 2),
        ("files", []),
        ("unknown", "field"),
        ("unknown", "\ud800"),
    ],
)
def test_native_inventory_rejects_invalid_or_unknown_fields(
    tmp_path: Path,
    field: str,
    value: object,
) -> None:
    root = native_fixture(tmp_path / "package")
    inventory = json.loads((root / "native-inventory.json").read_text())
    inventory[field] = value
    _ = (root / "native-inventory.json").write_text(json.dumps(inventory))
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def test_native_archive_rejects_shared_instruction_text(tmp_path: Path) -> None:
    root = native_fixture(tmp_path / "package")
    _ = (root / "AGENTS.md").write_text("Unrecorded instruction.\n")
    seal(root)
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize(
    "file",
    [
        "profiles.json",
        "unselected/skills/rogue/SKILL.md",
        "owner/other.py",
        "owner/instructions/rogue.md",
    ],
)
def test_native_archive_rejects_files_outside_the_inventory(tmp_path: Path, file: str) -> None:
    root = native_fixture(tmp_path / "package")
    extra = root / file
    extra.parent.mkdir(parents=True, exist_ok=True)
    _ = extra.write_text("Unselected payload.\n")
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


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


@pytest.mark.parametrize(
    "mutation", ["changed-adapter", "changed-skill", "missing-prompt", "unlisted-file"]
)
def test_native_inventory_rejects_damaged_or_unlisted_payload(
    tmp_path: Path, mutation: str
) -> None:
    root = native_fixture(tmp_path / "package")
    if mutation == "changed-adapter":
        _ = (root / "owner/native.ts").write_text("changed")
    elif mutation == "changed-skill":
        _ = (root / "owner/skills/example/SKILL.md").write_text("changed")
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
