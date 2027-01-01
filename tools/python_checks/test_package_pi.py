from __future__ import annotations

import hashlib
import json
import os
import tarfile
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pytest
import xchg_project
from xchg_ir import Harness

from tools.package_pi import MAX_JSON_DEPTH, Code, Packed, Rejected, package, read_json

if TYPE_CHECKING:
    from collections.abc import Callable

ROOT = Path(__file__).resolve().parents[2]
AUTHORED = ("AGENTS.md", "marketplace-lock.json", "native-inventory.json")


def fixture(root: Path) -> Path:
    """A Pi tree as xchg writes it: its own lock, and no file that the packager writes."""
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
    skill.chmod(0o755)
    _ = (root / "marketplace.json").write_text(
        json.dumps({"name": "slopsentral", "plugins": [{"name": "owner", "path": "owner"}]})
    )
    write_lock(root, plugin_record(root))
    return root


def plugin_record(root: Path, name: str = "owner") -> dict[str, object]:
    """What xchg locks for one plugin of the fixture."""
    plugin = root / name
    files = {
        file.relative_to(plugin).as_posix(): file for file in plugin.rglob("*") if file.is_file()
    }
    return {
        "name": name,
        "path": f".pi/slopsentral/{name}",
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
    root = fixture(tmp_path / "package")
    result = package(root, tmp_path / "output")
    assert isinstance(result, Packed)
    assert_archive_binds(root, result, tmp_path / "extracted")


def test_projected_xchg_tree_becomes_a_package(tmp_path: Path) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    run = xchg_project.prepare(ROOT, scratch, xchg_project.checkout())
    _ = xchg_project.project(Harness.PI, run, xchg_project.Output(ROOT, tmp_path / "projected"))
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
    root = fixture(tmp_path / "package")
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
    root = fixture(tmp_path / "package")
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
    root = fixture(tmp_path / "package")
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
    root = fixture(tmp_path / "package")
    write_lock(root, plugin_record(root) | change)
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)


def test_xchg_tree_rejects_a_plugin_that_its_lock_records_twice(tmp_path: Path) -> None:
    root = fixture(tmp_path / "package")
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
    root = fixture(tmp_path / "package")
    _ = (root / "xchg-lock.json").write_bytes(data)
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)


# `json.loads` accepts this nesting, and `json.dumps` with an indent raises a `RecursionError`.
PARSED_NESTING = "[" * 2_000 + "]" * 2_000


def add_nested_field(file: Path, nesting: str) -> None:
    """Add one field to the JSON object of a file as text, which needs no encoder."""
    text = file.read_text().rstrip().removesuffix("}").rstrip()
    _ = file.write_text(f'{text}, "extra": {nesting}}}')
    assert "extra" in json.loads(file.read_text())


def test_xchg_tree_rejects_a_manifest_nested_too_deep_to_write(tmp_path: Path) -> None:
    root = fixture(tmp_path / "package")
    add_nested_field(root / "package.json", PARSED_NESTING)
    assert package(root, tmp_path / "output", version="9.9.9") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def test_xchg_tree_rejects_a_catalog_nested_past_the_depth_limit(tmp_path: Path) -> None:
    root = fixture(tmp_path / "package")
    add_nested_field(root / "marketplace.json", PARSED_NESTING)
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def test_xchg_tree_keeps_a_shallow_manifest_field_with_another_version(tmp_path: Path) -> None:
    """The nearest accepted manifest: the packager writes it again with the field and the version."""
    root = fixture(tmp_path / "package")
    add_nested_field(root / "package.json", "[[1]]")
    expected = json.loads((root / "package.json").read_bytes()) | {"version": "9.9.9"}
    result = package(root, tmp_path / "output", version="9.9.9")
    assert isinstance(result, Packed)
    assert expected["extra"] == [[1]]
    archive = extracted(result, tmp_path / "extracted")
    assert json.loads((archive / "package.json").read_bytes()) == expected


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
    root = fixture(tmp_path / "package")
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
    root = fixture(tmp_path / "package")
    catalog = {"name": "slopsentral", "plugins": plugins}
    _ = (root / "marketplace.json").write_text(json.dumps(catalog))
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)


def test_a_tree_without_the_lock_of_xchg_is_rejected(tmp_path: Path) -> None:
    root = fixture(tmp_path / "package")
    (root / "xchg-lock.json").unlink()
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def test_a_file_name_that_utf8_cannot_hold_is_rejected(tmp_path: Path) -> None:
    root = fixture(tmp_path / "package")
    try:
        _ = (root / "owner" / os.fsdecode(b"\xff.md")).write_text("Reference.\n")
    except OSError:
        pytest.skip("this file system refuses the name")
    write_lock(root, plugin_record(root))
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def test_native_package_needs_no_runtime_peer_prompt_or_extension(tmp_path: Path) -> None:
    root = fixture(tmp_path / "package")
    manifest = json.loads((root / "package.json").read_text())
    manifest["pi"] |= {"prompts": [], "extensions": []}
    _ = (root / "package.json").write_text(json.dumps(manifest))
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
    root = fixture(tmp_path / "package")
    manifest = json.loads((root / "package.json").read_text())
    match mutation:
        case "extension":
            _ = (root / "owner/extension.ts").write_text("export default function (pi) {}\n")
            manifest["pi"]["extensions"] = ["./owner/extension.ts"]
        case "peer":
            manifest["peerDependencies"] = {"@earendil-works/pi-coding-agent": "*"}
        case "missing-skill":
            (root / "owner/skills/example/SKILL.md").unlink()
            _ = (root / "owner/skills/example/README.md").write_text("No skill.\n")
        case "repeated-skill":
            other = root / "owner/more/skills/example/SKILL.md"
            other.parent.mkdir(parents=True)
            _ = other.write_text("---\nname: example\ndescription: Other.\n---\nOther.\n")
            manifest["pi"]["skills"].append("./owner/more/skills/example")
        case "no-skills":
            manifest["pi"]["skills"] = []
        case "escape":
            manifest["pi"]["skills"] = ["../example"]
    _ = (root / "package.json").write_text(json.dumps(manifest))
    # The lock holds the changed plugin, so only the selection can be the cause.
    write_lock(root, plugin_record(root))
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
            if file.is_file() and file.name != "xchg-lock.json"
        }
        authored = {"package/" + name for name in AUTHORED}
        assert set(packed.getnames()) == set(expected) | authored
        for member in packed.getmembers():
            if member.name in authored:
                assert member.mode == 0o644
                continue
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
    link.symlink_to(root / "marketplace.json")
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    link.unlink()
    (root / "marketplace.json").unlink()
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
    root = fixture(tmp_path / "package")
    extra = root / file
    extra.parent.mkdir(parents=True, exist_ok=True)
    _ = extra.write_text("Unselected payload.\n")
    assert package(root, tmp_path / "output") == Rejected(Code.INVALID_PACKAGE)
    assert not (tmp_path / "output").exists()


def test_the_inventory_binds_the_version_that_a_release_states(tmp_path: Path) -> None:
    root = fixture(tmp_path / "package")
    result = package(root, tmp_path / "output", version="4.0.3")
    assert isinstance(result, Packed)
    manifest = json.loads((root / "package.json").read_text()) | {"version": "4.0.3"}
    _ = (root / "package.json").write_text(json.dumps(manifest, indent=2) + "\n")
    assert_archive_binds(root, result, tmp_path / "extracted")


@pytest.mark.parametrize(
    "roots",
    [["../outside"], ["./other/subagents"], ["./owner/subagents"] * 2, []],
)
def test_registration_must_match_inventoried_child_directories(
    tmp_path: Path, roots: list[str]
) -> None:
    root = fixture(tmp_path / "package")
    profile = root / "owner/subagents/example.md"
    profile.parent.mkdir()
    _ = profile.write_text("Read only.\n")
    manifest = root / "package.json"
    write_lock(root, plugin_record(root))

    def register(paths: list[str]) -> None:
        value = json.loads(manifest.read_text())
        value["pi-subagents"] = {"agents": paths}
        _ = manifest.write_text(json.dumps(value))

    register(["./owner/subagents"])
    assert isinstance(package(root, tmp_path / "valid"), Packed)
    register(roots)
    assert package(root, tmp_path / "invalid") == Rejected(Code.INVALID_PACKAGE)
