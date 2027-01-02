from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from importlib.machinery import ModuleSpec, SourceFileLoader
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

MODULE_PATH = Path(__file__).resolve().parents[1] / "kotlin-horizontalization-check"
LOADER = SourceFileLoader("kotlin_horizontalization_check", str(MODULE_PATH))
SPEC: ModuleSpec | None = importlib.util.spec_from_loader(LOADER.name, LOADER)
assert SPEC is not None
assert SPEC.loader is not None
kotlin_horizontalization_check: ModuleType = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = kotlin_horizontalization_check
SPEC.loader.exec_module(kotlin_horizontalization_check)


class KotlinHorizontalizationCheckTest(unittest.TestCase):
    def test_all_reads_a_linked_source_root(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            (repo / "shared").mkdir()
            _ = (repo / "shared/A.kt").write_text("class A\n", encoding="utf-8")
            (repo / "src/main").mkdir(parents=True)
            (repo / "src/main/kotlin").symlink_to(repo / "shared")

            files = kotlin_horizontalization_check.all_kotlin_source_files(repo)

            assert files == [repo / "src/main/kotlin/A.kt"]

    def test_collect_findings_reports_large_flat_package(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            package = repo / "src/main/kotlin/com/acme/orders"
            package.mkdir(parents=True)
            changed_file = package / "OrderCase0.kt"
            for index in range(8):
                file_path = package / f"OrderCase{index}.kt"
                _ = file_path.write_text(f"class OrderCase{index}\n", encoding="utf-8")

            findings = kotlin_horizontalization_check.collect_findings(repo, [changed_file])

            assert any(
                finding.severity == "concern"
                and finding.path == "src/main/kotlin/com/acme/orders"
                and finding.evidence["directKotlinFiles"] == 8
                for finding in findings
            )

    def test_declaration_text_cannot_establish_unrelated_top_level_owners(self) -> None:
        examples = [
            "class Outer {\n    class Nested\n}\n",
            "/*\nclass Mentioned\nclass Another\n*/\nclass Owner\n",
            'val example = """\nclass Mentioned\nclass Another\n"""\n',
            "sealed interface Outcome\ndata class Success(val value: String) : Outcome\n",
            "interface Capability\nclass Implementation : Capability\n",
        ]
        for example in examples:
            with self.subTest(example=example), tempfile.TemporaryDirectory() as directory:
                repo = Path(directory)
                package = repo / "src/main/kotlin/com/acme"
                package.mkdir(parents=True)
                source = package / "Owner.kt"
                _ = source.write_text(example, encoding="utf-8")
                findings = kotlin_horizontalization_check.collect_findings(repo, [source])
                assert findings == []


if __name__ == "__main__":
    _ = unittest.main()
