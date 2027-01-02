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
The program runs with the interpreter of the sweep. When it has other dependencies, run `fault_sweep.py` with a Python
environment that has them.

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
| `output` | `JSON`, `TEXT`, or `JSON_OR_EMPTY` for a program that can end without a report |
| `tools` | Commands that get a [stand-in](../scripts/fault_tool.py), so that they can fail or die. Another command can only fail to start |
| `modules`, `installs` | Files beside the program that it imports, and files to copy into the world |
| `answers` | The content of each URL. [A local proxy](../scripts/fault_network.py) gives it, and no other URL exists |
| `protect` | Files that must always have their old or their new content. Without them, a run that is killed proves nothing |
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
| `FOREIGN_WRITE` | tried to change a file outside the synthetic user's files. The kernel refuses such a change by another command without this finding |
| `UNREACHED` | has an effect that no case reaches |
| `NOT_INJECTED` | did not meet the failure, so the run proves nothing |

Repair the whole class: put one boundary around the effects that share an outcome, stage each file beside its
destination and rename it, and use `Path.walk(on_error=...)` where `rglob` ignores a directory that it cannot read.

Give each case a valid input and a successful result where you can. When the normal run already ends in a refusal, a
second failure is difficult to see.

## Limits

The sweep supports Python programs, and its tests run on Linux. There, [the kernel](../scripts/fault_sandbox.py) refuses each
change to the content or the name of a file outside the synthetic world, also in a child process, and the report has
`"containment": "KERNEL"`. With `PYTHON`, a child process that is not Python has no such limit: give it a stand-in in `tools`.
A change of mode, owner, or time by such a child is never refused, and a change of an extended attribute is never refused. The kernel
limit also covers `/dev/shm`, so `multiprocessing` fails with `Permission denied`. Where the system does not list the children of a process, as on a
Mac, a process that leaves the process group of the program can outlive the run. When a file system refuses a name that is not UTF-8, `skipped` in the
report names that user. The sweep makes one failure in each run; a path without read permission stays unreadable for the whole run.
The list of effects comes from the calls in the source. It does not see an effect that a library starts by itself, or a function
that the program passes as a value. Of two effects on one line, it can miss the one that no case reaches.
It always reports `os.system`, because it cannot make that call fail; use `subprocess`.
After a removal that fails, the sweep does not report the files that remain. Python reports no event for `stat`,
`fsync`, or a write to an open file; only the full-disk user reaches such a write. A child process that is not Python
can fail only as a whole. A server that never answers is not simulated.
A matcher or parser with a wrong model of its input language is another class of defect: use [generated input](tests.md) against
the real tool.
