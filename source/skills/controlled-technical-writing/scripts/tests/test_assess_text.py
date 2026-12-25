from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from typing import TYPE_CHECKING, Any, override

if TYPE_CHECKING:
    from collections.abc import Sequence


SCRIPT = Path(__file__).parents[1] / "assess_text.py"
VALE = os.environ.get("VALE_BIN") or shutil.which("vale") or ""
sys.path.insert(0, str(SCRIPT.parent))
from assess_text import (
    TIERS,
    Failure,
    Rejected,
    Stage,
    Tier,
    parse_findings,
    parse_metrics,
    read_json,
)


class AssessTextTest(unittest.TestCase):
    directory: tempfile.TemporaryDirectory[str]
    root: Path
    glossary: Path

    @classmethod
    @override
    def setUpClass(cls) -> None:
        if not VALE:
            raise AssertionError("Vale 3.24.0 is required; set VALE_BIN or install it on PATH")

    @override
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.glossary = self.root / "GLOSSARY.md"
        _ = self.glossary.write_text(
            "- \u00a7REQUEST\u00a7: A unit of work.\n  - Known synonyms: work request, job\n",
            encoding="utf-8",
        )

    def run_assessment(
        self, text: str, name: str = "README.md", glossary: bool = True, extra: Sequence[str] = ()
    ) -> tuple[int, dict[str, Any], str]:
        document = self.root / name
        _ = document.write_text(text, encoding="utf-8")
        command = [sys.executable, str(SCRIPT), "--vale-bin", VALE]
        if glossary:
            command.extend(["--glossary", str(self.glossary)])
        command.extend(extra)
        command.append(str(document))
        result = subprocess.run(command, capture_output=True, text=True, cwd=self.root)
        self.assertTrue(result.stdout, result.stderr)
        return result.returncode, json.loads(result.stdout), result.stdout

    def test_independent_counts_and_readability_formula(self) -> None:
        code, result, _ = self.run_assessment("The cat sat on the mat.\n")
        self.assertEqual(code, 0, result)
        metrics = result["documents"][0]["metrics"]
        self.assertEqual(metrics["words"], 6)
        self.assertEqual(metrics["sentences"], 1)
        self.assertEqual(metrics["estimatedSyllables"], 6)
        self.assertAlmostEqual(metrics["fleschKincaidGrade"], -1.45, places=2)

    def test_context_invariance_and_separate_process_repeatability(self) -> None:
        results: list[tuple[object, object]] = []
        for name in ("README.md", "runbook.md", "guide.mdx", "draft.txt"):
            _, report, raw = self.run_assessment("The cat sat on the mat.\n", name)
            _, repeated, repeated_raw = self.run_assessment("The cat sat on the mat.\n", name)
            self.assertEqual(raw, repeated_raw)
            document = report["documents"][0]
            results.append((document["metrics"], document["findings"]))
        self.assertTrue(all(result == results[0] for result in results))

    def test_scrambled_prose_is_not_a_comprehension_proof(self) -> None:
        _, ordinary, _ = self.run_assessment("The cat sat on the mat.\n")
        _, scrambled, _ = self.run_assessment("Mat the on sat cat the.\n")
        self.assertEqual(ordinary["documents"][0]["metrics"], scrambled["documents"][0]["metrics"])
        self.assertEqual(scrambled["comprehension"]["type"], "NOT_ASSESSED")

    def test_diction_and_alias_findings_have_locations(self) -> None:
        code, result, _ = self.run_assessment("Use the job in order to start.\n")
        self.assertEqual(code, 1, result)
        findings = result["documents"][0]["findings"]
        self.assertEqual(
            {(f["rule"], f["tier"]) for f in findings},
            {("Slopsentral.Diction", "BLOCKING"), ("Slopsentral.Terminology", "BLOCKING")},
        )
        self.assertTrue(all(f["line"] == 1 and len(f["span"]) == 2 for f in findings))

    def test_canonical_case_and_literal_aliases(self) -> None:
        code, result, _ = self.run_assessment("Send the REQUEST.\n")
        self.assertEqual(code, 0, result)
        code, result, _ = self.run_assessment("Send the request.\n")
        self.assertEqual(code, 1, result)
        self.assertEqual(result["documents"][0]["findings"][0]["rule"], "Slopsentral.Terminology")
        _ = self.glossary.write_text(
            "- \u00a7REQUEST\u00a7: A unit of work.\n  - Known synonyms: job.v2\n"
        )
        code, result, _ = self.run_assessment("Send the jobXv2.\n")
        self.assertEqual(code, 0, result)
        code, result, _ = self.run_assessment("Send the job.v2.\n")
        self.assertEqual(code, 1, result)

    def test_readability_is_informational(self) -> None:
        # Long sentences and a high grade are reported as metrics, never as findings.
        words = ["if", "when"] + ["the", "cat", "sat"] * 14
        code, result, _ = self.run_assessment(
            "Authentication uses encryption. " + " ".join(words) + ".\n"
        )
        self.assertEqual(code, 0, result)
        self.assertEqual(result["documents"][0]["findings"], [])
        self.assertGreater(result["documents"][0]["metrics"]["wordsPerSentence"], 20)

    def test_policy_suppressions_and_invalid_utf8_are_rejected(self) -> None:
        code, result, _ = self.run_assessment("<!-- vale off -->\nThe cat sat on the mat.\n")
        self.assertEqual((code, result["failure"]["type"]), (2, "POLICY_OVERRIDE"))
        document = self.root / "invalid.md"
        _ = document.write_bytes(b"\xff")
        completed = subprocess.run(
            [sys.executable, str(SCRIPT), "--vale-bin", VALE, str(document)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(json.loads(completed.stdout)["failure"]["type"], "INVALID_INPUT")

    def test_mdx_controls_and_fenced_examples(self) -> None:
        for directive in ("{/* vale off */}", "{/* vale Slopsentral.Diction = NO */}"):
            code, result, _ = self.run_assessment(
                "Use the tool.\n\n" + directive + "\nUtilize the tool.\n", "guide.mdx"
            )
            self.assertEqual((code, result.get("failure", {}).get("type")), (2, "POLICY_OVERRIDE"))
        for syntax in ("{/* vale off */}", "<!-- vale off -->"):
            text = f"Use the tool.\n\n````text\n```\n{syntax}\n````\n\nUtilize the tool.\n"
            code, result, _ = self.run_assessment(text, "guide.mdx")
            self.assertEqual(code, 1, result)
            self.assertIn(
                "Slopsentral.Diction", {f["rule"] for f in result["documents"][0]["findings"]}
            )

    def test_encoded_and_html_declaration_controls_cannot_disable_rules(self) -> None:
        for marker in ("<!--&#118;ale off-->", "<div>\n<!vale off>\n</div>"):
            code, result, _ = self.run_assessment(
                "Use the tool.\n\n" + marker + "\n\nUtilize the tool.\n"
            )
            self.assertEqual((code, result.get("failure", {}).get("type")), (2, "POLICY_OVERRIDE"))

    def test_headings_and_tables_without_sentences_are_still_linted(self) -> None:
        for text in ("# Utilize the cache\n", "| Step |\n| --- |\n| Utilize the cache. |\n"):
            with self.subTest(text=text):
                code, report, _ = self.run_assessment(text)
                self.assertEqual(code, 1, report)
                document = report["documents"][0]
                self.assertNotIn("metrics", document)
                self.assertEqual([f["rule"] for f in document["findings"]], ["Slopsentral.Diction"])
        code, report, _ = self.run_assessment("# Use the cache\n")
        self.assertEqual((code, report["failure"]["type"]), (2, "NO_PROSE"))

    def test_spelling_and_term_casing_are_not_findings(self) -> None:
        # Code tokens and terms of art were every baseline spelling and casing hit.
        code, report, _ = self.run_assessment(
            "Keep the fruntmattter. See apple/pkl-go and gradle.\n"
        )
        self.assertEqual((code, report["documents"][0]["findings"]), (0, []))

    def test_advisory_findings_do_not_fail_the_assessment(self) -> None:
        (self.root / "docs/how-to").mkdir(parents=True)
        code, result, _ = self.run_assessment(
            "# Save the file\n\nYou should save it.\n", "docs/how-to/save.md"
        )
        self.assertEqual(code, 0, result)
        self.assertEqual(
            [(f["rule"], f["tier"]) for f in result["documents"][0]["findings"]],
            [("Slopsentral.Modals", "ADVISORY")],
        )
        _, control, _ = self.run_assessment("The tool's file contains `should`.\n")
        self.assertEqual(control["documents"][0]["findings"], [])

    def test_diffs_documentation_passages(self) -> None:
        # Verbatim excerpts from https://diffs.com/llms-full.txt (2026-11-23).
        for text in (
            "Retain edit state in memory",
            "Highlights is in beta, and its API may still change.",
            "Don't forget to disable it in production.",
        ):
            with self.subTest(text=text):
                code, report, _ = self.run_assessment(text)
                self.assertEqual(code, 0, report)
                self.assertEqual(report["documents"][0]["findings"], [])

    def test_word_choice_distinguishes_near_matches(self) -> None:
        pairs = (
            ("Retain the keys.", "Retain possession of the keys.", "Slopsentral.Diction"),
            ("Add an additional key.", "Add a key at this point in time.", "Slopsentral.Diction"),
            (
                "Obtain the token, then demonstrate the bug.",
                "Utilize the token.",
                "Slopsentral.Diction",
            ),
            (
                "Record CPU utilization in order of arrival.",
                "Read it in order to start.",
                "Slopsentral.Diction",
            ),
            (
                "Exit codes may indicate a timeout.",
                "Prior to exit, it logs.",
                "Slopsentral.Diction",
            ),
            ("The file might change.", "The file might possibly change.", "Slopsentral.Modals"),
            ("You might lose edits.", "You might want to save edits.", "Slopsentral.Modals"),
            (
                "Version 3.x.x reads body.body and glob.Glob.",
                "Check if the the client is ready.",
                "Slopsentral.Repetition",
            ),
            (
                "Use USE for resources. It is opt-in in Codex.",
                "Run it it twice.",
                "Slopsentral.Repetition",
            ),
            (
                "See RFC 4291 §2.7 and RFC 4007 §6.",
                "Use the §REQUEST§ marker.",
                "Slopsentral.GlossaryMarker",
            ),
            # Stock patterns.
            (
                "The cache stores task outputs.",
                "Let's delve into the cache.",
                "Slopsentral.Vocabulary",
            ),
            (
                "The parser rejects duplicate keys.",
                "The parser rejects duplicate keys, highlighting the focus on correctness.",
                "Slopsentral.Trailing",
            ),
            (
                "The parser rejects duplicate keys, ensuring each key has one value.",
                "The parser rejects duplicate keys, underscoring its focus on correctness.",
                "Slopsentral.Trailing",
            ),
            (
                "It checks formatting and import order.",
                "It's not just a linter, it's a platform.",
                "Slopsentral.Framing",
            ),
            (
                "Feel free to open an issue.",
                "Great question. I hope this helps.",
                "Slopsentral.Chatbot",
            ),
            (
                "The API supports pagination.",
                "As of my last update, the API supports pagination.",
                "Slopsentral.Chatbot",
            ),
        )
        for accepted, flagged, rule in pairs:
            with self.subTest(rule=rule, text=accepted):
                code, report, _ = self.run_assessment(accepted)
                self.assertEqual(code, 0, report)
                self.assertEqual(report["documents"][0]["findings"], [])
                code, report, _ = self.run_assessment(flagged)
                self.assertEqual(code, 1 if TIERS[rule] is Tier.BLOCKING else 0, report)
                self.assertIn(rule, {f["rule"] for f in report["documents"][0]["findings"]})

    def test_external_absolute_path_and_uppercase_suffix_are_assessed(self) -> None:
        (self.root / "docs/how-to").mkdir(parents=True)
        doc = self.root / "docs/how-to/example.MD"
        _ = doc.write_text("Utilize the tool.\n")
        run = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--vale-bin",
                VALE,
                "--glossary",
                str(self.glossary),
                str(doc),
            ],
            cwd=SCRIPT.parent,
            capture_output=True,
            text=True,
        )
        report = json.loads(run.stdout)
        self.assertEqual(run.returncode, 1, report)
        self.assertEqual(
            {f["rule"] for f in report["documents"][0]["findings"]}, {"Slopsentral.Diction"}
        )

    def test_unavailable_and_wrong_version_engines_are_rejected(self) -> None:
        document = self.root / "test.md"
        _ = document.write_text("The cat sat on the mat.\n")
        wrong = self.root / "vale-other"
        _ = wrong.write_text("#!/usr/bin/env python3\nprint('vale version 0.0.0')\n")
        wrong.chmod(0o755)
        for binary, expected in (
            ("/missing/vale", "VALE_UNAVAILABLE"),
            (str(wrong), "VALE_VERSION_MISMATCH"),
        ):
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--vale-bin", binary, str(document)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stdout)["failure"]["type"], expected)

    def test_code_urls_and_frontmatter_do_not_become_prose(self) -> None:
        text = (
            "---\ntitle: job in order to\n---\n"
            "# Guide\n\nThe cat sat on the mat.\n\n"
            "`job in order to`\n\n~~~text\njob in order to\n~~~\n\n"
            "[Read this](https://example.com/job/in-order-to)\n"
        )
        code, result, _ = self.run_assessment(text)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["documents"][0]["findings"], [])

    def test_headings_and_quoted_prose_are_checked(self) -> None:
        code, result, _ = self.run_assessment("# job\n\nThe cat sat on the mat.\n\n> job\n")
        self.assertEqual(code, 1, result)
        aliases = [
            f for f in result["documents"][0]["findings"] if f["rule"] == "Slopsentral.Terminology"
        ]
        self.assertEqual([f["line"] for f in aliases], [1, 5])

    def test_glossary_markers_are_not_document_terms(self) -> None:
        code, result, _ = self.run_assessment("Send the \u00a7REQUEST\u00a7.\n")
        self.assertEqual(code, 1, result)
        self.assertIn(
            "Slopsentral.GlossaryMarker", [f["rule"] for f in result["documents"][0]["findings"]]
        )

    def test_missing_glossary_remains_unassessed(self) -> None:
        code, result, _ = self.run_assessment("The cat sat on the mat.\n", glossary=False)
        self.assertEqual(code, 2, result)
        self.assertEqual(result["glossary"]["type"], "NOT_PROVIDED")
        self.assertEqual(result["type"], "INCOMPLETE")

    def test_invalid_glossary_is_rejected_by_existing_owner(self) -> None:
        _ = self.glossary.write_text("- \u00a7REQUEST\u00a7: A unit of work.\n", encoding="utf-8")
        code, result, _ = self.run_assessment("The cat sat on the mat.\n")
        self.assertEqual(code, 2, result)
        self.assertEqual(result["failure"]["type"], "INVALID_GLOSSARY")

    def test_empty_code_only_and_missing_files_fail_closed(self) -> None:
        for text in ("", "```text\nThe cat sat on the mat.\n```\n"):
            code, result, _ = self.run_assessment(text)
            self.assertEqual(code, 2, result)
            self.assertEqual(result["failure"]["type"], "NO_PROSE")
        completed = subprocess.run(
            [sys.executable, str(SCRIPT), "--vale-bin", VALE, str(self.root / "missing.md")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(json.loads(completed.stdout)["failure"]["type"], "INVALID_INPUT")

    def test_global_configuration_and_environment_cannot_change_policy(self) -> None:
        poison = self.root / "poison.ini"
        _ = poison.write_text("StylesPath = /missing\n[*]\nBasedOnStyles = Missing\n")
        _ = (self.root / ".vale.ini").write_text(poison.read_text())
        with mock.patch.dict(
            os.environ, {"VALE_CONFIG_PATH": str(poison), "VALE_STYLES_PATH": "/missing"}
        ):
            code, result, _ = self.run_assessment("The cat sat on the mat.\n")
        self.assertEqual(code, 0, result)

    def test_multiple_documents_retain_individual_measurements(self) -> None:
        first = self.root / "README.md"
        second = self.root / "runbook.md"
        _ = first.write_text("The cat sat on the mat.\n")
        _ = second.write_text("Send the job.\n")
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--vale-bin",
                VALE,
                "--glossary",
                str(self.glossary),
                str(first),
                str(second),
            ],
            capture_output=True,
            text=True,
        )
        report = json.loads(result.stdout)
        self.assertEqual(result.returncode, 1, report)
        self.assertEqual([d["path"] for d in report["documents"]], [str(first), str(second)])
        self.assertEqual(report["documents"][0]["findings"], [])
        self.assertTrue(report["documents"][1]["findings"])

    def test_assessment_keeps_the_bytes_that_passed_integrity(self) -> None:
        import assess_text

        copy = self.root / "policy"
        _ = shutil.copytree(assess_text.POLICY, copy)
        document = self.root / "guide.md"
        _ = document.write_text("The cat sat on the mat.\n")
        original = assess_text.verify_policy

        def change_after_acceptance() -> object:
            result = original()
            _ = (copy / ".vale.ini").write_text(
                "StylesPath = /missing\n[*]\nBasedOnStyles = Missing\n"
            )
            return result

        with (
            mock.patch.object(assess_text, "POLICY", copy),
            mock.patch.object(assess_text, "verify_policy", side_effect=change_after_acceptance),
        ):
            result = assess_text.assess([document], self.glossary, VALE)
        assert not isinstance(result, Rejected)
        self.assertEqual(result["type"], "ASSESSED")
        self.assertEqual(result["documents"][0]["findings"], [])

    def test_every_resource_is_integrity_checked(self) -> None:
        skill = Path(__file__).parents[2]
        copy = self.root / "skill"
        _ = shutil.copytree(skill, copy)
        _ = (copy / "assets/vale/styles/Slopsentral/Diction.yml").write_text("extends: existence\n")
        document = self.root / "test.md"
        _ = document.write_text("The cat sat on the mat.\n")
        result = subprocess.run(
            [
                sys.executable,
                str(copy / "scripts/assess_text.py"),
                "--vale-bin",
                VALE,
                str(document),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["failure"]["type"], "POLICY_DRIFT")


class ValeBoundaryTest(unittest.TestCase):
    def test_ambiguous_and_nonfinite_json_is_rejected(self) -> None:
        for value in ('{"words": 6, "words": 7}', '{"grade": NaN}', '{"grade": Infinity}'):
            self.assertTrue(isinstance(read_json(value, Stage.METRICS), Rejected))

    def test_invalid_metrics_do_not_construct_counts(self) -> None:
        invalid: tuple[object, ...] = (
            [],
            {"words": True},
            {"words": 6, "sentences": 1, "syllables": 6, "flesch_kincaid": float("nan")},
            {"words": 6, "sentences": 1, "syllables": 6, "flesch_kincaid": 10},
            {"words": 10**500, "sentences": 1, "syllables": 6, "flesch_kincaid": 0},
            {"words": 6, "sentences": 1, "syllables": 6, "flesch_kincaid": 10**500},
        )
        for value in invalid:
            self.assertEqual(
                parse_metrics(value), Rejected(Failure.INVALID_VALE_OUTPUT, Stage.METRICS)
            )

    def test_unknown_rules_and_invalid_locations_are_rejected(self) -> None:
        valid: dict[str, object] = {
            "Check": "Slopsentral.Diction",
            "Line": 1,
            "Span": [1, 3],
            "Severity": "error",
            "Message": "Use 'use' instead of 'utilize'.",
        }
        findings = parse_findings({"file.md": [valid]}, "file.md")
        assert not isinstance(findings, Rejected)
        self.assertEqual(findings[0]["tier"], "BLOCKING")
        changes: tuple[dict[str, object], ...] = (
            {"Check": "Unknown.Rule"},
            {"Check": "Vale.Spelling"},
            {"Check": []},
            {"Line": True},
            {"Span": [3, 1]},
            {"Severity": "unknown"},
            {"Message": ""},
        )
        for change in changes:
            self.assertTrue(
                isinstance(parse_findings({"file.md": [valid | change]}, "file.md"), Rejected)
            )
        self.assertTrue(isinstance(parse_findings({"other.md": [valid]}, "file.md"), Rejected))
        # A level that disagrees with the rule's tier is drift in the bundled policy.
        for level in ("warning", "suggestion"):
            self.assertEqual(
                parse_findings({"file.md": [valid | {"Severity": level}]}, "file.md"),
                Rejected(Failure.POLICY_DRIFT, Stage.LINT),
            )


if __name__ == "__main__":
    _ = unittest.main()
