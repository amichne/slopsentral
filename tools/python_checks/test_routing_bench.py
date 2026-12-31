from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, replace
from pathlib import Path

import knowledge_ledger as ledger
import pytest

from tools.routing_bench import (
    Governing,
    Reason,
    Rejected,
    Task,
    Trial,
    file_universe,
    files_read,
    governing,
    load_trial,
    parse_answer,
    parse_tasks,
    score,
    summarize,
)

ROOT = Path(__file__).resolve().parents[2]
OWNER = "guidance/source-graph.md"
TASK = Task("hook", "Add a hook.", (OWNER,), ("validate-source-graph",))
CHECKOUT = Path("/work/routing-bench/repo")


def tree(root: Path, *paths: str) -> ledger.Universe:
    """Commit `paths` to a fresh repository and return it as the trial's universe."""
    _ = subprocess.run(["git", "init", "--quiet", str(root)], check=True)
    for path in ("AGENTS.md", *paths):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        _ = target.write_text("# Guidance\n")
    universe = ledger.default_universe(root)
    assert isinstance(universe, ledger.Universe)
    return universe


def answer(*files: str, checks: str = "node tools/validate-source-graph.mjs") -> str:
    return json.dumps({"governing_files": list(files), "checks": [checks]})


def test_committed_task_sets_parse() -> None:
    for name in ("slopsentral.json", "dotfiles.json"):
        document = json.loads((ROOT / "source/evals/routing-bench" / name).read_text())
        assert not isinstance(parse_tasks(document), Rejected)


def test_slopsentral_governing_documents_resolve_in_this_tree() -> None:
    document = json.loads((ROOT / "source/evals/routing-bench/slopsentral.json").read_text())
    tasks = parse_tasks(document)
    assert not isinstance(tasks, Rejected)
    universe = ledger.default_universe(ROOT)
    assert isinstance(universe, ledger.Universe)
    unresolved = {
        (task.id, path) for task in tasks for path in governing(task, universe).unresolved
    }
    assert unresolved == set()


@pytest.mark.parametrize(
    "document",
    [
        [],
        [{"id": "a", "task": "t", "governing_any": [], "checks_all": ["x"]}],
        [{"id": "a", "task": "t", "governing_any": ["x.md"], "checks_all": ["("]}],
        [{"id": "a", "task": "t", "governing_any": ["x.md"], "checks_all": ["x"]}] * 2,
        # Governing entries are repository paths, not patterns.
        [{"id": "a", "task": "t", "governing_any": ["docs/x\\.md"], "checks_all": ["x"]}],
        [{"id": "a", "task": "t", "governing_any": ["../x.md"], "checks_all": ["x"]}],
        [{"id": "a", "task": "t", "governing_any": ["/x.md"], "checks_all": ["x"]}],
    ],
)
def test_invalid_task_sets_are_rejected(document: object) -> None:
    assert isinstance(parse_tasks(document), Rejected)


def test_governing_paths_resolve_in_the_trial_tree(tmp_path: Path) -> None:
    universe = tree(tmp_path / "repo", "docs/kept.md")
    task = Task("t", "t", ("docs/kept.md", "docs/deleted.md"), ("x",))
    assert governing(task, universe) == Governing(("docs/kept.md",), ("docs/deleted.md",))


def test_naming_a_deleted_file_with_no_reads_earns_no_credit(tmp_path: Path) -> None:
    # Regression: the deleted owner used to pass on the answer text alone.
    universe = tree(tmp_path / "repo")
    result = score(TASK, governing(TASK, universe), (), answer(OWNER))
    assert (result.named_governing, result.read_governing, result.checks_ok) == (
        False,
        False,
        True,
    )
    assert not result.passed


def test_naming_an_existing_owner_passes_without_a_read(tmp_path: Path) -> None:
    universe = tree(tmp_path / "repo", OWNER)
    result = score(TASK, governing(TASK, universe), (), answer(OWNER))
    assert (result.named_governing, result.read_governing, result.passed) == (True, False, True)


def test_reading_an_existing_owner_passes_without_naming_it(tmp_path: Path) -> None:
    universe = tree(tmp_path / "repo", OWNER)
    commands = (f"/bin/zsh -lc 'cat {OWNER}'",)
    result = score(TASK, governing(TASK, universe), commands, answer("AGENTS.md"))
    assert (result.named_governing, result.read_governing, result.passed) == (False, True, True)


def test_a_missing_check_fails_even_when_the_owner_is_reached(tmp_path: Path) -> None:
    universe = tree(tmp_path / "repo", OWNER)
    result = score(TASK, governing(TASK, universe), (), answer(OWNER, checks="npm test"))
    assert (result.named_governing, result.checks_ok, result.passed) == (True, False, False)
    assert not score(TASK, governing(TASK, universe), (), "not json").passed


def test_checkout_paths_and_fragments_name_the_owner(tmp_path: Path) -> None:
    universe = tree(tmp_path / "repo", OWNER)
    found = governing(TASK, universe)
    for named in (f"{CHECKOUT}/{OWNER}", f"./{OWNER}", f"`{OWNER}#checks`"):
        assert score(TASK, found, (), answer(named), CHECKOUT).named_governing, named


def test_both_spellings_of_a_symlinked_checkout_name_the_owner(tmp_path: Path) -> None:
    real = tmp_path / "real"
    universe = tree(real, OWNER)
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    found = governing(TASK, universe)
    for spelling in (link, real.resolve()):
        named = f"{spelling}/{OWNER}"
        result = score(TASK, found, (f"cat {named}",), answer(named), link)
        assert (result.named_governing, result.read_governing) == (True, True), named


def test_the_file_universe_reads_the_checkout_without_plugins(tmp_path: Path) -> None:
    _ = tree(tmp_path / "repo", "docs/kept.md")
    universe = file_universe(tmp_path / "repo")
    assert isinstance(universe, ledger.Universe)
    task = Task("t", "t", ("docs/kept.md", "docs/deleted.md"), ("x",))
    assert governing(task, universe) == Governing(("docs/kept.md",), ("docs/deleted.md",))


def test_a_nested_file_does_not_name_or_read_the_root_file(tmp_path: Path) -> None:
    task = Task("t", "t", ("AGENTS.md",), ("x",))
    universe = tree(tmp_path / "repo", "docs/AGENTS.md")
    result = score(
        task, governing(task, universe), ("cat docs/AGENTS.md",), answer("docs/AGENTS.md")
    )
    assert (result.named_governing, result.read_governing) == (False, False)


def test_read_detection_needs_a_path_token() -> None:
    tracked = ("AGENTS.md", OWNER, "docs/AGENTS.md")
    read = files_read((f"/bin/zsh -lc 'cat {OWNER}'", "sed -n 1,9p ./AGENTS.md"), tracked)
    assert read == ("AGENTS.md", OWNER)


def test_answers_parse_from_the_last_json_object() -> None:
    assert parse_answer("prefix " + answer(OWNER, checks="validate-source-graph")) == (
        OWNER,
        "validate-source-graph",
    )


def trial(rep: int) -> Trial:
    return Trial(
        variant="a",
        task="t",
        rep=rep,
        passed=rep == 0,
        reached_governing=True,
        named_governing=rep != 1,
        read_governing=rep == 1,
        unresolved_governing=(),
        checks_ok=rep == 0,
        input_tokens=100 * (rep + 1),
        cached_input_tokens=0,
        commands=3,
        files_read=("AGENTS.md",),
    )


def test_summary_reports_pass_counts_both_governing_signals_and_medians() -> None:
    summary = summarize([trial(rep) for rep in range(3)])
    assert summary["variants"] == {
        "a": {
            "trials": 3,
            "passed": 1,
            "namedGoverning": 2,
            "readGoverning": 1,
            "medianInputTokens": 200,
            "meanInputTokens": 200,
            "medianFilesRead": 1,
        }
    }


def test_a_recorded_trial_round_trips(tmp_path: Path) -> None:
    record = tmp_path / "t-0.json"
    recorded = replace(trial(0), unresolved_governing=("docs/gone.md",))
    _ = record.write_text(json.dumps(asdict(recorded)))
    assert load_trial(record) == recorded


@pytest.mark.parametrize(
    "change", [{"rep": "0"}, {"passed": 1}, {"files_read": "docs/a.md"}, {"files_read": [1]}]
)
def test_a_record_with_a_value_of_another_type_is_rejected(
    tmp_path: Path, change: dict[str, object]
) -> None:
    record = tmp_path / "t-0.json"
    _ = record.write_text(json.dumps(asdict(trial(0)) | change))
    assert load_trial(record) == Rejected(Reason.STALE_RECORD, str(record))


def test_a_record_from_the_old_grader_is_rejected(tmp_path: Path) -> None:
    record = tmp_path / "t-0.json"
    old = {
        key: value
        for key, value in asdict(trial(0)).items()
        if key not in {"named_governing", "read_governing", "unresolved_governing"}
    }
    _ = record.write_text(json.dumps(old))
    assert isinstance(load_trial(record), Rejected)
