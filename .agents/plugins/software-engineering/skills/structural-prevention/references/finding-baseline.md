# Finding baseline

Use this only when existing violations cannot reach zero in one change. The
[command](../scripts/finding_baseline.py) compares one detector report with a
file of exact counts. A new violation fails. A repair also fails until its row
is lowered, so that the finding cannot return.

## Commands

Replace `<skill-dir>` with this skill's installed directory.

```sh
uv run --locked --script <skill-dir>/scripts/finding_baseline.py adopt \
  --baseline config/lint/baseline.tsv --report report.json
uv run --locked --script <skill-dir>/scripts/finding_baseline.py check \
  --baseline config/lint/baseline.tsv --report report.json --since origin/main
```

`adopt` writes the first baseline and never replaces one. `check` is the gate.
Use `--since` with the target branch in CI. Without it, a person can raise a row
by hand, or delete the record of a repaired rule, and pass. CI needs enough Git
history to find the merge base.

In CI, run a pinned copy of the command. An installed plugin on a developer's
computer does not make a check in CI.

## Rows

A row is `PATH`, `RULE` and `COUNT`, separated by tabs. A line that starts with
`#` is a comment, so a path that starts with `#` gets the prefix `./`.

A rule with no findings has one row, `RULE` and `0`. Keep that row permanently.
It shows that the rule is enforced, so that a returned finding counts as growth
and not as a new rule. `adopt` sees only rules with findings. Add a zero row by
hand for each other rule of the detector.

## Report

The detector writes one JSON object:

```json
{"schema_version": 1, "files": 212, "unparsed": [],
 "findings": [{"path": "src/a.ts", "line": 9, "rule": "raw-json"}]}
```

`files` is the number of files that it read. `unparsed` names each file that it
could not read completely. Paths are relative to the repository root. The
`kotlin-design-practices` syntax lint writes this shape when you run it from the
root on whole paths. Many tools skip a file that they cannot parse and still
exit 0, so an adapter must collect those files. Never write an empty `unparsed`
without that evidence.

## Outcomes

| Outcome | Exit | Next action |
| --- | --- | --- |
| `HELD` | 0 | Continue. Report `adopted_rules`: they had no earlier total |
| `ADOPTED` | 0 | Commit the file with the change that adds the gate |
| `VIOLATIONS` | 1 | Repair each `added` finding. Replace each `stale` row with its `row`, or delete it when that is empty. Add the `row` of each `dropped` rule. Never raise a row for new code |
| `INCOMPLETE_REPORT` | 2 | Scan every file, or repair the parser. This is not a pass |
| `INVALID_REPORT`, `INVALID_BASELINE` | 2 | Correct the entry that `detail` names |
| `BASELINE_EXISTS` | 2 | Edit the rows that `check` names |
| `GIT_FAILED` | 2 | Correct the revision, or fetch its history |
| `UNREADABLE_INPUT`, `UNWRITABLE_BASELINE`, `INVALID_ARGUMENTS` | 2 | Correct what `detail` names |

For a moved file, change the path in its rows. `--since` compares the total of
each rule, so a move does not count as growth.

## Limits

A weaker detector reports fewer findings. When each rule has zero findings,
this command cannot see the change. The [gate ratchet](gate-ratchet.md) can.

A count does not say which finding is new. A change that repairs one finding and
adds another of the same rule in the same file passes. The new name of a rule
appears in `adopted_rules`, not as growth. So does a rule that never had a row.
Review the baseline's difference in each change.
