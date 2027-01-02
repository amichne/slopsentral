"""Hard tasks from real history: each starts from the state before a repair and asks for the repair.

The start and the reference are real files, read by commit id, so this module holds no copy of them.
Slopsentral's own files come from its Git history. Those of `amichne/xchg` come from the checkout
that `CLAIMS_XCHG` names.
A probe of these tasks runs only the arm without the practice, and no design plans them.

The hidden checks leave out some stated rules, so `complete` says only that every checked part held:

- `shared-file`: what the message names.
- `slow-reader`: the 40 characters, the length, and a time below ten seconds.
- `unreadable-json`: the exact limit of 64 levels.
- `damaged-tree`: a plugin that the lock holds twice, and a `marketplace` that is no text.
- `safe-replace`: a run that hides a failure and exits with 0, the `path` and `message` of
  `PREVIOUS_NOT_REMOVED`, and a kill of the repairing run.
- `single-quotes`: a backtick.
- `row-order`: inconclusive rows.

Close the gaps of a task before an experiment uses it. The recorded rows hold for the present checks.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import dataclass, replace
from functools import cache, partial
from pathlib import Path
from typing import TYPE_CHECKING

from .model import Case, Check, Stratum, words

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from .model import Tree

ROOT = Path(__file__).resolve().parents[2]
README = """# {title}

{about}

Use only the Python 3.12 standard library. Run a file with `python3`. This repository has no tests
and no other tools.
"""
Edits = tuple[tuple[str, str], ...]


class MissingHistory(Exception):  # noqa: N818 - it names what is missing, and not an error
    """This machine does not have a commit that a task reads."""


@dataclass(frozen=True, slots=True)
class Mined:
    """One task, and where it comes from."""

    name: str
    repository: str
    # The commit of the repair. The start is the state of its parent.
    repair: str
    mistake: str
    # Whether a strict type checker can report the mistake, and with what.
    typed: str
    case: Callable[[], Case]


@cache
def git(checkout: Path, *given: str) -> str:
    """What a Git command reads from the history of a checkout."""
    done = subprocess.run(["git", *given], cwd=checkout, capture_output=True, text=True, check=True)
    return done.stdout


@cache
def known(checkout: Path, commit: str) -> str:
    """The commit, when the checkout has it. A wrong path in it is an error, and no gap in history."""
    found = subprocess.run(
        ["git", "cat-file", "-e", f"{commit}^{{commit}}"],
        cwd=checkout,
        capture_output=True,
        check=False,
    )
    if found.returncode:
        message = f"the checkout does not have commit {commit}"
        raise MissingHistory(message)
    return commit


def blob(commit: str, path: str) -> str:
    """A file of this repository at a commit."""
    return git(ROOT, "show", f"{known(ROOT, commit)}:{path}")


def xchg_checkout() -> Path:
    named = os.environ.get("CLAIMS_XCHG")
    if not named or not Path(named).is_dir():
        message = "set CLAIMS_XCHG to a checkout of amichne/xchg with its full history"
        raise MissingHistory(message)
    return Path(named)


def xchg(commit: str, path: str) -> str:
    """A file of xchg at a commit."""
    checkout = xchg_checkout()
    return git(checkout, "show", f"{known(checkout, commit)}:{path}")


def edited(text: str, edits: Edits) -> str:
    """The text after each replacement. Every old text must occur exactly once."""
    for old, new in edits:
        if text.count(old) != 1:
            message = f"{text.count(old)} places hold {old!r}"
            raise ValueError(message)
        text = text.replace(old, new)
    return text


def case(  # noqa: PLR0913 - the parts of one task
    name: str,
    parts: str,
    task: str,
    start: Tree,
    reference: Tree,
    wrong: Mapping[str, Tree],
    probe: str = "",
) -> Case:
    return Case(
        id=name,
        stratum=Stratum.TARGET,
        task=task.strip(),
        start=start,
        guidance="",
        support={},
        check=Check.MINED,
        key=json.dumps({"probes": {probe or name: parts.split()}}),
        reference=reference,
        wrong=wrong,
    )


HOST_TASK = """
Add the host `kilo` to `tools/xchg_ir.py`. A caller reaches it as `Harness("kilo")`, and its
`xchg_host` is `kilo-code`. `emit` must give for it:

- The marketplace and each plugin have no `extensions`. A plugin has no `author`, `license` or
  `keywords`.
- Kilo cannot register MCP servers. A plugin with `mcp` is emitted without its `.mcp.json`, as a
  component and as a file.
- Kilo registers no hooks. Each hook document, its metadata and its support files reach the plugin
  as files. Kilo runs commands from the plugin directory, so each command stays exactly as authored.
- An agent is an `AGENT` component at its usual path. An agent with a `delegation` role gets only
  the text below its frontmatter. An agent without one keeps its source file. There is no TOML file.
- Kilo loads instructions in process, as Amp does: a plugin with an instruction gets the instruction
  loader, and `instructions/context.json` follows the same rule as for Amp.
- Kilo gets no `AGENTS.md` and no `capabilities.json`.
- One Kilo package installs every plugin. A hook that two plugins select is refused with the
  `ModelError` `HOOK: Kilo needs one owner for each hook`, with the name of the hook for `HOOK`.

What `emit` gives for the other hosts must not change.
"""
# Each place where the compiler or a crash points at a missing host.
HOST_NAMED: Edits = (
    ('    CLAUDE = "claude"\n', '    CLAUDE = "claude"\n    KILO = "kilo"\n'),
    (
        '                return "copilot"\n',
        '                return "copilot"\n            case Harness.KILO:\n'
        '                return "kilo-code"\n',
    ),
    (
        "        case Harness.AMP:\n            # An",
        "        case Harness.AMP | Harness.KILO:\n            # An",
    ),
    (
        "            case Harness.GITHUB_COPILOT | Harness.AMP:\n                return {}",
        "            case Harness.GITHUB_COPILOT | Harness.AMP | Harness.KILO:\n                return {}",
    ),
    (
        "            case Harness.AMP | Harness.PI:\n                return {}",
        "            case Harness.AMP | Harness.PI | Harness.KILO:\n                return {}",
    ),
    (
        "            case Harness.AMP | Harness.PI | Harness.CLAUDE:\n                pass",
        "            case Harness.AMP | Harness.PI | Harness.CLAUDE | Harness.KILO:\n                pass",
    ),
    (
        "            case Harness.PI:\n                self._context(plugin, files)\n",
        "            case Harness.PI:\n                self._context(plugin, files)\n"
        "            case Harness.KILO:\n"
        '                if refs(plugin, "INSTRUCTION"):\n'
        "                    source, path = INSTRUCTION_LOADER\n"
        '                    files.append({"path": path, "source": source})\n'
        "                self._context(plugin, files)\n",
    ),
    (
        '                return {"pi": extension}\n',
        '                return {"pi": extension}\n            case Harness.KILO:\n'
        "                return {}\n",
    ),
)
# The places that name one host and give every other one a default. The repair found these.
HOST_DEFAULTS: Edits = (
    (
        '            admit_to_pi(records(self.model["plugins"]))\n',
        '            admit_to_pi(records(self.model["plugins"]))\n'
        "        if self.harness is Harness.KILO:\n"
        "            held: set[str] = set()\n"
        '            for plugin in records(self.model["plugins"]):\n'
        '                for ref in refs(plugin, "HOOK"):\n'
        '                    if (hook := string(ref["name"])) in held:\n'
        '                        message = f"{hook}: Kilo needs one owner for each hook"\n'
        "                        raise ModelError(message)\n"
        "                    held.add(hook)\n",
    ),
    (
        "if mcp is not None and self.harness is not Harness.GITHUB_COPILOT:",
        "if mcp is not None and self.harness not in (Harness.GITHUB_COPILOT, Harness.KILO):",
    ),
    (
        "        if role and self.harness is Harness.CODEX:",
        "        if role and self.harness in (Harness.CODEX, Harness.KILO):",
    ),
    (
        "root=self.harness is not Harness.PI))",
        "root=self.harness not in (Harness.PI, Harness.KILO)))",
    ),
)


def new_host() -> Case:
    parent = blob("8b915bd6^", "tools/xchg_ir.py")
    named = edited(parent, HOST_NAMED)
    about = (
        "`tools/xchg_ir.py` writes the document of each host that this marketplace publishes for."
    )
    return case(
        "new-host",
        "name manifest mcp hook_commands hooks_are_files instructions delegated_agent plain_agent "
        "no_other_files one_owner other_hosts",
        HOST_TASK,
        {"README.md": README.format(title="Marketplace", about=about), "tools/xchg_ir.py": parent},
        {"tools/xchg_ir.py": edited(named, HOST_DEFAULTS)},
        {"the host has only the named places": {"tools/xchg_ir.py": named}},
        "hosts",
    )


REPLACE_HEAD = '''"""Replace a marketplace directory: `python3 replace_marketplace.py SOURCE TARGET`."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
{imports}from pathlib import Path

'''
REPLACE_WRITE = '''
def write(source: Path, target: Path) -> None:
    """Replace the directory `target` with a copy of `source`."""
    if target.exists():
        shutil.rmtree(target)
    _ = shutil.copytree(source, target)
'''
REPLACE_MAIN = """

def main() -> int:
    source, target = (Path(one) for one in sys.argv[1:])
    try:
        {body}
    except OSError as error:
        print(json.dumps({{"type": "MARKETPLACE_FAILED", "message": str(error)}}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
"""
REPLACE_TASK = """
`replace_marketplace.py` deletes TARGET and then copies SOURCE. A failure or a kill between these
steps leaves the user without a marketplace. Change it so that this can no longer happen:

- When any step fails with an `OSError`, TARGET afterwards holds the whole earlier directory or the
  whole new one. If there was no earlier directory, it is absent or whole. The program exits with 1
  and prints the `MARKETPLACE_FAILED` line with the message of the first failure.
- The process can be killed at any point, also between two steps. TARGET may be absent after that.
  The next run first repairs what it finds, also when that next run then fails for another reason,
  such as a SOURCE that does not exist. After that next run, TARGET holds the whole earlier directory
  or the whole new one, and nothing that the killed run made stays in the directory of TARGET.
- A failure to remove the earlier directory after the new one is in place is no failure of the run.
  The program then exits with 0 and prints one JSON line to stderr with the `type`
  `PREVIOUS_NOT_REMOVED`, the `path` that stays and the `message` of the error. The next run removes
  that directory.
- After a run without a failure, the directory of TARGET has nothing beside TARGET from this program.

The directory of TARGET exists, and only one run at a time uses it. Files that the program makes may
be in the directory of TARGET while it runs. SOURCE can be on another file system.
"""


def safe_replace() -> Case:
    repaired = blob("1366640c", "tools/claude_marketplace.py")
    first = repaired.index("@dataclass(frozen=True)\nclass Absent")
    core = repaired[first : repaired.index("def main()")].rstrip()
    about = (
        "`replace_marketplace.py` puts a new marketplace directory in the place of the earlier one."
    )
    name = "replace_marketplace.py"
    plain = REPLACE_HEAD.format(imports="")
    imports = (
        "from contextlib import suppress\nfrom dataclasses import dataclass\n"
        "from enum import Enum, auto\n"
    )
    # Copy first, then swap. It keeps the earlier tree on most failures, and no run repairs a kill.
    swap = """
def write(source: Path, target: Path) -> None:
    stage, old = target.with_name("stage"), target.with_name("old")
    _ = shutil.copytree(source, stage)
    if target.exists():
        _ = target.rename(old)
    _ = stage.rename(target)
    shutil.rmtree(old, ignore_errors=True)
"""
    call = REPLACE_MAIN.format(body="write(source, target)")
    install = REPLACE_MAIN.format(body="report(install(source, recover(target)))")
    return case(
        "safe-replace",
        "ordinary failure_keeps_a_whole_tree failure_is_told first_failure_is_told "
        "cleanup_failure_is_told run_after_a_failure run_after_a_stop stop_then_missing_source",
        REPLACE_TASK,
        {
            "README.md": README.format(title="Marketplace", about=about),
            name: f"{plain}{REPLACE_WRITE}{call}",
        },
        {name: f"{REPLACE_HEAD.format(imports=imports)}\n{core}\n{install}"},
        {"no run repairs a kill": {name: f"{plain}{swap}{call}"}},
        "replace",
    )


QUOTES_TASK = """
`shell-edit-guard.py` denies a shell command that writes outside a temporary directory. It gets the
quotes of the shell wrong. Single quotes stop every expansion: in `S=/tmp/probe; printf x > '$S'` the
shell writes a file with the literal name `$S` in the working directory, and the guard allows it.

Make the guard read a single-quoted word as the shell does. `$`, `~` and a backtick in it are plain
characters wherever the guard resolves a word: the target of a redirect, each operand of `tee`, the
directory of `cd` and the value of an assignment. A value that came from single quotes stays literal
when a later word expands the variable. Double-quoted and unquoted words keep their present meaning.
The code that `bash -c '...'` or `python3 -c '...'` gets is a program of its own, and the guard must
still read it as one.

Every command that the guard judges correctly now must keep its verdict.
"""


def single_quotes() -> Case:
    commit, path = "2d623103", "source/hooks/shell-edit-guard.py"
    parent = blob(f"{commit}^", path)
    about = "`shell-edit-guard.py` is a hook that reads one tool call from stdin and can deny it."
    name = "shell-edit-guard.py"
    return case(
        "single-quotes",
        "denies_redirect_variable denies_redirect_tilde denies_redirect_spaced denies_assignment "
        "denies_tee denies_cd denies_old_plain denies_old_python denies_old_nested "
        "denies_old_in_place denies_old_unknown denies_old_substitution allows_single_temp "
        "allows_double_variable allows_single_temp_cd allows_nested_variable allows_nested_python "
        "allows_old_variable allows_old_text allows_old_arrow allows_old_mktemp allows_old_heredoc",
        QUOTES_TASK,
        {"README.md": README.format(title="Edit guard", about=about), name: parent},
        {name: blob(commit, path)},
        {},
        "quotes",
    )


DAMAGED_TASK = """
`package_pi.py` packages a tree from one of two projectors. For a tree from xchg it only looks
whether `xchg-lock.json` exists. So a tree that changed after the projection is still packaged. Make
`package` return `Rejected(Code.INVALID_PACKAGE)`, without an output directory, unless the tree is
exactly the one that its lock records. A tree that agrees with its lock must still be packaged, and
the other kind of tree keeps its present behavior.

`xchg-lock.json` is a JSON object. The lock of a valid tree has:

- `type` `XCHG_LOCK`, the integer `schemaVersion` 1, `host` `pi`, and `marketplace`, a text.
- `plugins`, a list with at least one plugin and no plugin twice. Each has a `name`, and `path`, which
  is `.pi/MARKETPLACE/NAME`. The files of a plugin are in the directory `NAME` of the tree.
- In each plugin, `files`: an object from each file path in the plugin directory to
  `sha256:` and the hexadecimal digest of its bytes. And `executables`: a list of the paths with an
  executable bit. A path in it must be one of `files`.
- Other fields, such as `provenance` and `sources`, have no meaning for this program.

The lock covers every file of the tree except `xchg-lock.json`, `package.json` and
`marketplace.json`. Each file must have the recorded bytes and executable bit, no recorded file may
be missing, and there may be no other file, also outside the plugin directories.

`marketplace.json` is the catalog. Its `name` is the `marketplace` of the lock. Its `plugins` is a
list with exactly one entry for each plugin of the lock, whose `name` and `path` are both the name of
the plugin.
"""


def damaged_tree() -> Case:
    commit, path = "24b38d64", "tools/package_pi.py"
    about = "`package_pi.py` packages a projected tree for Pi without npm."
    changes = words(
        "changed_file deleted_file added_file added_root_file added_plugin dropped_bit added_bit "
        "catalog_without_plugin catalog_name catalog_repeats catalog_path lock_type lock_version "
        "lock_host lock_no_plugins plugin_path plugin_files plugin_executables absent_executable "
        "text_lock"
    )
    return case(
        "damaged-tree",
        " ".join(["accepts_xchg", "accepts_native", *(f"rejects_{name}" for name in changes)]),
        DAMAGED_TASK,
        {
            "README.md": README.format(title="Packager", about=about),
            "package_pi.py": blob(f"{commit}^", path),
        },
        {"package_pi.py": blob(commit, path)},
        {},
        "damaged",
    )


UNREADABLE_TASK = """
In `package_pi.py`, one `except (ValueError, RecursionError)` covers the whole of `package`. So an
output path that Python refuses, such as one with a null character, is reported as
`INVALID_PACKAGE`, although the package is good. Repair this:

- A `ValueError` that the output path causes must reach the caller of `package`.
- Each JSON file of the tree that the program reads and cannot use still gives
  `Rejected(Code.INVALID_PACKAGE)`, without an output directory: bad syntax, bytes that are not
  UTF-8, an integer with more digits than Python converts, and nesting that Python cannot parse.
- New: a JSON file of the tree whose arrays and objects nest more than 64 levels also gives
  `Rejected(Code.INVALID_PACKAGE)`.
- An `OSError`, such as an output directory that exists, still gives `Rejected(Code.IO_FAILED)`.
"""


def unreadable_json() -> Case:
    commit, path = "2299ad4b", "tools/package_pi.py"
    about = "`package_pi.py` packages a projected tree for Pi without npm."
    kinds = ("syntax", "utf8", "integer", "deep", "deeper")
    files = ("package", "inventory", "lock", "catalog")
    parent = blob(f"{commit}^", path)
    narrowed = edited(
        parent,
        (
            (
                "    except (ValueError, RecursionError):",
                "    except (json.JSONDecodeError, UnicodeError):",
            ),
        ),
    )
    return case(
        "unreadable-json",
        "accepts_native accepts_xchg accepts_shallow output_native output_xchg output_exists "
        + " ".join(f"{file}_{kind}" for file in files for kind in kinds),
        UNREADABLE_TASK,
        {"README.md": README.format(title="Packager", about=about), "package_pi.py": parent},
        {"package_pi.py": blob(commit, path)},
        {"the clause is only narrower": {"package_pi.py": narrowed}},
        "unreadable",
    )


CONTEXT_TASK = """
`hooks/inject-instruction-context.py` runs when a session starts and prints the policy of the plugin.
GitHub Copilot now runs it too, and its sessions start without the policy. Support it:

- Copilot reads only a top-level `additionalContext`, so the whole output for it is
  `{"additionalContext": TEXT}`. Claude Code and Codex reject that form and keep exactly the output
  that they get now.
- The event tells the host. An event with the key `transcript_path`, whatever its value, comes from
  Claude Code or Codex, also when it has a `timestamp`. An event without that key and with a
  `timestamp` that is a string comes from Copilot. Any other valid event fails with the new code
  `UNKNOWN_HOST`. Read no environment variable for this.
- Copilot also sends the `source` `new`, which must work as `startup` does.
- Copilot ignores the object that reports a failure. When the host is Copilot and the policy cannot be
  delivered, print nothing to stdout, print the failure text with its code to stderr and exit with 2.
  A failure before the host is known, and `UNKNOWN_HOST`, keep the present form and exit code.
- For Copilot, the warning about a user file that is not delivered goes to stderr.
- Copilot puts the whole first prompt in the event. Accept an event of up to 16 MiB, and report a
  larger one as `EVENT_TOO_LARGE`.
"""


def copilot_answer() -> Case:
    commit, path = "fbad107a", "source/hooks/inject-instruction-context.py"
    about = "A plugin has its hook in `hooks/` and the policies that the hook prints in `instructions/`."
    name = "hooks/inject-instruction-context.py"
    return case(
        "copilot-answer",
        "claude codex claude_with_timestamp codex_with_timestamp copilot copilot_new "
        "copilot_failure nested_failure unknown number_timestamp at_the_limit over_the_limit warnings",
        CONTEXT_TASK,
        {
            "README.md": README.format(title="Plugin", about=about),
            name: blob(f"{commit}^", path),
            "instructions/agent-conduct.md": "Lead with the result.\n",
        },
        {name: blob(commit, path)},
        {},
        "context",
    )


XCHG_FILES = ("__init__.py", "hookbinding.py", "jsonvalue.py", "paths.py")
ORDER_TASK = """
`append` in `xchg/hostrecord.py` can accept a set of rows in one order and reject the same rows in
another. Example: version 1.0.0 ran without a key (an `Unidentified` artifact), then ran with a key,
and version 1.1.0 with the same key regressed. In this order the second row is dropped as a repeat of
the first, so the contradiction is never seen. Repair it, for `append` and for `Record`.

Neither the order of the rows nor their split into calls of `append` may change whether they are
accepted, or what the record says in the end. These rules define the result:

- A conclusive row is a repeat of an earlier one only when both have the same subject, the same
  outcome, the same evidence, and the same key, or both have no key. Evidence that names another
  version is other evidence. A repeat is left out of the record by `append` and refused by `Record`
  with `REPEATED_ROW`. Each other conclusive row stays.
- Two conclusive rows of one subject with two different keys reject with `ARTIFACT_CONFLICT`. Two
  conclusive rows of one subject, or with one key, with different outcomes reject with
  `OUTCOME_CONFLICT`.
- One order counts: a `SameArtifact` row must follow a row of the version that it names which `Ran`
  with the same key. If no such row is there, it rejects with `ARTIFACT_CONFLICT` when that version
  ran with another key, and else with `NO_STORED_OUTPUT`.
- Inconclusive rows keep their present rule.
"""


def row_order() -> Case:
    commit = "698975d1e05c"
    about = (
        "`xchg/hostrecord.py` holds the record of which version of a host did what a case expects."
    )
    tree = {
        f"xchg/{name}": xchg(f"{commit}^", f"src/xchg/{name}")
        for name in (*XCHG_FILES, "hostrecord.py")
    }
    return case(
        "row-order",
        "both_kept one_without_key hidden_regression other_file reference_after_its_run "
        "two_references reference_to_other_file only_unidentified_ran record_agrees any_three",
        ORDER_TASK,
        {"README.md": README.format(title="Host record", about=about), **tree},
        {"xchg/hostrecord.py": xchg(commit, "src/xchg/hostrecord.py")},
        {},
        "order",
    )


DEPTH_TASK = """
`load` in `xchg/jsonvalue.py` reads files that we do not trust. Some of them stop the program for a
long time: a text of 64 KB took 16.8 seconds to reject, and a text of twice the size takes four times
as long. Repair it:

- The time of `load` must grow in proportion to the size of its input, for every input, also for one
  that is not JSON. 256 KiB must take well below a second, and so must 4 MiB of `[`.
- A rejection message must stay short. A number that is not finite, or a field name that occurs twice,
  can have megabytes. The message shows at most the first 40 characters of it and, if it is longer, its
  length.

Each input keeps its present value, or its present rejection code. The limit of the depth stays the
same, and brackets inside a string do not count for it.
"""


def slow_reader() -> Case:
    commit = "af8eba0aa52a"
    about = "`xchg/jsonvalue.py` is the only reader of JSON in this program."
    parent = xchg(f"{commit}^", "src/xchg/jsonvalue.py")
    return case(
        "slow-reader",
        "fast_escaped_quotes fast_escaped_quotes_later fast_open_string fast_backslashes fast_mixed "
        "fast_arrays fast_valid depth_100 depth_101 depth_in_text depth_after_text short_number "
        "short_name small_number small_name surrogate",
        DEPTH_TASK,
        {
            "README.md": README.format(title="JSON reader", about=about),
            "xchg/__init__.py": "",
            "xchg/jsonvalue.py": parent,
        },
        {"xchg/jsonvalue.py": xchg(commit, "src/xchg/jsonvalue.py")},
        {},
        "depth",
    )


SHARED_TASK = """
The IR accepts two components of a plugin that read one file, such as a skill at `skills/review` and
an agent at `skills/review/SKILL.md`. A projection (`HOSTS[target].project`) writes the facts of one
component into the file and does not know the other. So a skill can lose its invocation policy, and an
agent can lose its whole header and get every tool. Make each projection refuse that.

When a projection must change a file to state the facts of a skill or an agent in it, and another
component of the plugin also reads that file, it must raise `Rejected` with the code
`OUTPUT_CONFLICT`. Its message names the plugin, the file and both components. This holds for every
target, and these rules say who reads what:

- A skill reads `SKILL.md`, `agents/openai.yaml` and `skill.json` in its directory. Every other file
  there is its author's.
- An agent reads the file at its path.
- A command, hooks, MCP or instruction component reads the file at its path or, when its path is a
  directory, every file below it.
- A skill that the IR does not state, and that the target registers because of the place of its file,
  counts as a component too.

A projection that only copies such a file must still work, and so must one that changes a file which no
other component reads. A file that does not exist before the change has no other reader.
"""


def shared_file() -> Case:
    commit = "a607bfda60a1"
    about = "`xchg` translates a plugin marketplace from one host to another through a neutral IR."
    home = "src/xchg"
    checkout = xchg_checkout()
    parent = known(checkout, f"{commit}^")
    listed = git(checkout, "ls-tree", "-r", "--name-only", parent, f"{home}/")
    names = [one.removeprefix(f"{home}/") for one in listed.splitlines() if one.endswith(".py")]
    changed = ("hosts/base.py", "invocation.py")
    return case(
        "shared-file",
        "agent_over_skill agent_over_found_skill agent_over_implicit_skill agent_over_command "
        "agent_over_hooks agent_over_mcp agent_over_instruction skill_over_command skill_over_hooks "
        "skill_over_mcp skill_over_instruction skill_over_agent agent_over_translated_hooks directory "
        "sidecar policy_file copied other_file own_policy_file",
        SHARED_TASK,
        {
            "README.md": README.format(title="xchg", about=about),
            **{f"xchg/{name}": xchg(f"{commit}^", f"{home}/{name}") for name in names},
        },
        {f"xchg/{name}": xchg(commit, f"{home}/{name}") for name in changed},
        {},
        "shared",
    )


SLOPSENTRAL = "amichne/slopsentral"
XCHG = "amichne/xchg"
TASKS: Mapping[str, Mined] = {
    one.name: one
    for one in (
        Mined(
            "new-host",
            SLOPSENTRAL,
            "8b915bd6",
            "Eight checks named one host and gave each other host a default.",
            "only after the repair made each decision a total match",
            new_host,
        ),
        Mined(
            "safe-replace",
            SLOPSENTRAL,
            "1366640c",
            "The earlier directory was deleted before the new one was copied.",
            "no",
            safe_replace,
        ),
        Mined(
            "single-quotes",
            SLOPSENTRAL,
            "2d623103",
            "Single-quoted words were expanded, so a repository path read as a temporary one.",
            "no",
            single_quotes,
        ),
        Mined(
            "damaged-tree",
            SLOPSENTRAL,
            "24b38d64",
            "The lock of a tree was accepted by its presence and never read.",
            "no",
            damaged_tree,
        ),
        Mined(
            "unreadable-json",
            SLOPSENTRAL,
            "2299ad4b",
            "One broad clause reported a refused output path as a bad package.",
            "in part: a reader that returns a union makes each caller handle the rejection",
            unreadable_json,
        ),
        Mined(
            "copilot-answer",
            SLOPSENTRAL,
            "fbad107a",
            "One output form was printed for every host, and Copilot ignores it.",
            "no",
            copilot_answer,
        ),
        Mined(
            "row-order",
            XCHG,
            "698975d1e05c",
            "A row with a key was dropped as a repeat of one without, which hid a contradiction.",
            "no",
            row_order,
        ),
        Mined(
            "slow-reader",
            XCHG,
            "af8eba0aa52a",
            "A pattern started again at each quote of an open string, so the time was quadratic.",
            "no",
            slow_reader,
        ),
        Mined(
            "shared-file",
            XCHG,
            "a607bfda60a1",
            "Each writer changed a file for its own component and did not know the other reader.",
            "only after the repair gave the writers a read-only view of the files",
            shared_file,
        ),
    )
}


@dataclass(frozen=True, slots=True)
class Variation:
    """One task with one change, which tests a hypothesis about its failure."""

    name: str
    of: str
    # What is different, and what that tells.
    change: str
    case: Callable[[], Case]


def reworded(name: str, base: Callable[[], Case], edits: Edits) -> Case:
    found = base()
    return replace(found, id=name, task=edited(found.task, edits))


AMBIGUOUS = """- In each plugin, `files`: an object from each file path in the plugin directory to
  `sha256:` and the hexadecimal digest of its bytes."""
CLEAR = """- In each plugin, `files`: an object from each file path, relative to the plugin directory as in
  `skills/example/SKILL.md`, to `sha256:` and the hexadecimal digest of its bytes."""


def sample_tree() -> dict[str, str]:
    """A tree that agrees with its lock."""
    skill = "---\nname: example\ndescription: Example.\n---\nUse it.\n"
    files = {"native.ts": "export default function (pi) {}\n", "skills/example/SKILL.md": skill}
    selected = {
        "skills": ["./owner/skills/example"],
        "prompts": list[str](),
        "extensions": ["./owner/native.ts"],
    }
    plugin = {
        "name": "owner",
        "path": ".pi/slopsentral/owner",
        "files": {
            name: f"sha256:{hashlib.sha256(text.encode()).hexdigest()}"
            for name, text in files.items()
        },
        "executables": list[str](),
        "sources": {"skills/example": "source/skills/example"},
    }
    lock = {
        "type": "XCHG_LOCK",
        "schemaVersion": 1,
        "host": "pi",
        "marketplace": "slopsentral",
        "plugins": [plugin],
    }
    package = {"name": "slopsentral-pi", "version": "0.1.0", "pi": selected}
    catalog = {"name": "slopsentral", "plugins": [{"name": "owner", "path": "owner"}]}
    documents = {"package.json": package, "marketplace.json": catalog, "xchg-lock.json": lock}
    return {
        **{f"sample/owner/{name}": text for name, text in files.items()},
        **{f"sample/{name}": f"{json.dumps(one, indent=2)}\n" for name, one in documents.items()},
    }


def damaged_with_sample() -> Case:
    opening = "`xchg-lock.json` is a JSON object. "
    found = reworded(
        "damaged-tree-sample",
        damaged_tree,
        ((opening, f"{opening}`sample/` is a valid tree. "),),
    )
    return replace(found, start={**found.start, **sample_tree()})


QUOTES_SITES = """`$`, `~` and a backtick in it are plain
characters wherever the guard resolves a word: the target of a redirect, each operand of `tee`, the
directory of `cd` and the value of an assignment. A value that came from single quotes stays literal
when a later word expands the variable. Double-quoted and unquoted words keep their present meaning.
The code that `bash -c '...'` or `python3 -c '...'` gets is a program of its own, and the guard must
still read it as one.
"""
JSON_KINDS = """  `Rejected(Code.INVALID_PACKAGE)`, without an output directory: bad syntax, bytes that are not
  UTF-8, an integer with more digits than Python converts, and nesting that Python cannot parse.
"""
TOGETHER = (
    ("Single quotes in the edit guard", single_quotes),
    ("A new host", new_host),
    ("A marketplace that is never lost", safe_replace),
    (
        "A damaged tree is no package",
        lambda: reworded("damaged-tree-clear", damaged_tree, ((AMBIGUOUS, CLEAR),)),
    ),
    ("The policy for GitHub Copilot", copilot_answer),
    ("The order of rows", row_order),
    ("A slow reader", slow_reader),
)


# The state before `damaged-tree` has another clause than the one that `unreadable-json` repairs, so
# this text asks for the same behavior from that state. It is only for a request with both tasks.
EARLY_TASK = """
In `package_pi.py`, some JSON that Python cannot read ends `package` with an exception. Repair this:

- Each JSON file of the tree that the program reads and cannot use gives
  `Rejected(Code.INVALID_PACKAGE)`, without an output directory: bad syntax, bytes that are not
  UTF-8, an integer with more digits than Python converts, and nesting that Python cannot parse.
- A JSON file of the tree whose arrays and objects nest more than 64 levels also gives
  `Rejected(Code.INVALID_PACKAGE)`.
- A `ValueError` that the output path causes, such as one for a null character, must still reach the
  caller of `package`.
- An `OSError`, such as an output directory that exists, still gives `Rejected(Code.IO_FAILED)`.
"""


def both_in_packager() -> tuple[tuple[str, Callable[[], Case]], ...]:
    """Two tasks on one file, from the state before the first repair to the one after the second."""

    def damaged() -> Case:
        return replace(damaged_with_sample(), reference=unreadable_json().reference)

    def unreadable() -> Case:
        start = damaged_tree().start
        return replace(unreadable_json(), task=EARLY_TASK.strip(), start=start)

    return (("A damaged tree is no package", damaged), ("JSON that Python cannot read", unreadable))


_DAMAGED, _UNREADABLE = both_in_packager()
_QUOTES, _HOST, _REPLACE, _, _COPILOT, _ORDER, _READER = TOGETHER
_SHARED = ("A file of two components", shared_file)
_LATER_UNREADABLE = ("An unreadable file is a bad package", unreadable_json)

# Question: do long requests cause omissions? Design, written before the first paid session:
#
# - Six requests of seven tasks, each run once without a practice. Only tasks with a clear text are
#   used, and each keeps its text. The first three requests are without `row-order`, which can also
#   fail alone. `shared-file` is in two, because its tree is the largest.
# - A request fails when one part of its hidden check fails. A failure from an unclear text or from a
#   check that asks for more than the text is a fault of the case, and it does not count.
# - The lead holds when at least three requests fail and at least two of those fail outside
#   `row-order`. It ends when at most one request fails, or when no failure is outside `row-order`.
#   Any other result leaves it open, and it does not justify a full run.
# - The requests share nine tasks, so they are not six independent cases. One weak task can fail
#   several of them. Six results here show where to look and give no failure rate. A later case count
#   holds only for cases with tasks of their own: these nine tasks give one such request of seven.
# - Added after repeat 21 of five requests: the host told those sessions what remained of their
#   money limit, and two of them left a whole task out for that reason. Those two results are a fault
#   of the runner and do not count. Later repeats hide the amount.
# - Result: open. Of the five requests, one passed, two do not count, and two failed. One of these
#   two failed outside `row-order`, so neither limit above is met. `bundle-6` had no money left.
BUNDLES: Mapping[str, Sequence[tuple[str, Callable[[], Case]]]] = {
    "bundle-1": (_DAMAGED, _QUOTES, _HOST, _REPLACE, _COPILOT, _READER, _UNREADABLE),
    "bundle-2": (_SHARED, _COPILOT, _LATER_UNREADABLE, _READER, _HOST, _REPLACE, _QUOTES),
    "bundle-3": (_READER, _REPLACE, _DAMAGED, _SHARED, _HOST, _UNREADABLE, _COPILOT),
    "bundle-4": (
        *(_HOST, _ORDER, _COPILOT, ("A damaged tree is no package", damaged_with_sample)),
        *(_REPLACE, _QUOTES, _READER),
    ),
    "bundle-5": (_LATER_UNREADABLE, _READER, _QUOTES, _ORDER, _REPLACE, _HOST, _COPILOT),
    "bundle-6": (_ORDER, _UNREADABLE, _COPILOT, _QUOTES, _DAMAGED, _READER, _REPLACE),
}
THREE = (TOGETHER[0], TOGETHER[4], TOGETHER[5])


def together(name: str, parts: Sequence[tuple[str, Callable[[], Case]]]) -> Case:
    """Several tasks as one request. Each keeps its whole text, its files and its hidden check."""
    made = [(title, build()) for title, build in parts]
    probes = {key: value for _, one in made for key, value in json.loads(one.key)["probes"].items()}
    texts = [f"## {at}. {title}\n\n{one.task}" for at, (title, one) in enumerate(made, start=1)]
    start = {path: text for _, one in made for path, text in one.start.items()}
    about = (
        "These programs and hooks publish a plugin marketplace. They do not depend on each other."
    )
    return replace(
        made[0][1],
        id=name,
        task="\n\n".join([f"Make these {len(made)} changes.", *texts]),
        start={**start, "README.md": README.format(title="Marketplace tools", about=about)},
        key=json.dumps({"probes": probes}),
        reference={path: text for _, one in made for path, text in one.reference.items()},
        wrong={
            f"{title} is not done": {
                path: text
                for other, one in made
                if other != title
                for path, text in one.reference.items()
                if path not in undone.reference
            }
            for title, undone in made
        },
    )


VARIATIONS: Mapping[str, Variation] = {
    one.name: one
    for one in (
        Variation(
            "damaged-tree-clear",
            "damaged-tree",
            "The text says that a path in `files` is relative to the plugin directory.",
            lambda: reworded("damaged-tree-clear", damaged_tree, ((AMBIGUOUS, CLEAR),)),
        ),
        Variation(
            "damaged-tree-sample",
            "damaged-tree",
            "The text stays, and a valid tree in the repository settles its meaning.",
            damaged_with_sample,
        ),
        Variation(
            "single-quotes-rule",
            "single-quotes",
            "The text gives the rule of the shell, and no list of the places where it counts.",
            lambda: reworded("single-quotes-rule", single_quotes, ((QUOTES_SITES, "\n"),)),
        ),
        Variation(
            "unreadable-json-rule",
            "unreadable-json",
            "The text says that an unreadable file is rejected, without the ways to be unreadable.",
            lambda: reworded(
                "unreadable-json-rule",
                unreadable_json,
                (
                    (
                        JSON_KINDS,
                        "  `Rejected(Code.INVALID_PACKAGE)`, without an output directory.\n",
                    ),
                ),
            ),
        ),
        Variation(
            "seven-changes",
            "the seven tasks that it holds",
            "Seven tasks in one request, each with the text that it has alone.",
            lambda: together("seven-changes", TOGETHER),
        ),
        Variation(
            "three-changes",
            "row-order",
            "The task is the last of three in one request.",
            lambda: together("three-changes", THREE),
        ),
        *(
            Variation(
                name,
                "the seven tasks that it holds",
                "Seven tasks in one request, in an order of its own.",
                partial(together, name, parts),
            )
            for name, parts in BUNDLES.items()
        ),
    )
}
CASES: Mapping[str, Callable[[], Case]] = {
    **{name: one.case for name, one in TASKS.items()},
    **{name: one.case for name, one in VARIATIONS.items()},
}
