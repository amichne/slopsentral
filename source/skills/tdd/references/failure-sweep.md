# Failure Sweep

A test of the normal run does not show what the program does when an effect fails. A list of edge cases from memory has the
cases that its author thought of. The sweep derives the cases from the program.

It records each file, process, and network effect of one normal run. Then it runs the program again for each effect and each
way in which that effect can fail, and once for each synthetic user. An effect in the source that no case reaches is a
finding, so the coverage is measured.

## Run It

`<skill-dir>` is the installed directory of this skill.

```bash
uv run --locked --script <skill-dir>/scripts/fault_sweep.py --root . cases/store.json
```

Exit 0 is `HELD`, exit 1 is `FINDINGS`, and exit 2 is `UNUSABLE_CASE`.

A case file names one program, its declared outcomes, and the cases that reach its effects:

```json
{
  "program": "tools/store.py",
  "tools": ["git"],
  "output": "JSON",
  "failures": [2],
  "cases": [
    {
      "name": "stores a page",
      "files": {"out.txt": "old"},
      "setup": [["git", "init", "-q"]],
      "arguments": ["--out", "{world}/out.txt"],
      "answers": {"https://example.com/page": "text"},
      "protect": ["out.txt"]
    }
  ]
}
```

| Field | Meaning |
| --- | --- |
| `failures` | The exit statuses that the program declares for a failure |
| `refusal` | A pattern for a failure that the program reports in its output with a success status |
| `tools` | Commands that get a [stand-in](../scripts/fault_tool.py), so that they can fail or die |
| `modules`, `installs` | Files beside the program that it imports, and files to copy into the world |
| `answers` | The content of each URL. [A local proxy](../scripts/fault_network.py) gives it, and no other URL exists |
| `protect` | Files that must always have their old or their new content |
| `volatile` | Patterns for values that differ between two equal runs |
| `degrades`, `partial`, `unreached` | The reason for each permitted exception. A reason that nothing needs is a finding |

In `degrades`, use `function`, `function:FAULT`, `:FAULT`, or a profile name. `{world}` is the directory of the synthetic user's
files, and `{root}` is the value of `--root`.

## Read The Findings

| Rule | The program |
| --- | --- |
| `CRASHED`, `UNDECLARED_EXIT`, `BAD_OUTPUT`, `HUNG` | did not end in a declared outcome |
| `HIDDEN` | reported success after a failure, with another result |
| `TORN` | left a protected file with a part of its content |
| `LEFT_BEHIND`, `PARTIAL` | left a staged file, or an incomplete change |
| `CHANGED` | gave another result for another user |
| `FOREIGN_WRITE` | tried to change a file outside the synthetic user's files |
| `UNREACHED` | has an effect that no case reaches |

Repair the whole class: put one boundary around the effects that share an outcome, stage each file beside its
destination and rename it, and use `Path.walk(on_error=...)` where `rglob` ignores a directory that it cannot read.

## Limits

The sweep supports Python programs on Linux and macOS. It makes one failure in each run. Python reports no event for `stat`,
`fsync`, or a write to an open file; only the full-disk user reaches such a write. A child process that is not Python
can fail only as a whole. A server that never answers is not simulated.
A matcher or parser with a wrong model of its input language is another class of defect: use [generated input](tests.md) against
the real tool.
