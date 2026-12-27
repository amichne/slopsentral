# Tree Snapshot

Use one snapshot per task to prove that only permitted paths changed.
The script reads Git and the files. It does not write the index, the worktree, or a ref.
`<skill-dir>` is the installed directory of this skill.

Before the first edit, record the starting state in a new file outside the repository.

```sh
uv run --locked --script <skill-dir>/scripts/tree_snapshot.py capture --root REPO --out FILE
```

Before staging, and again after a commit, compare the tree with that file.
List each file or directory that the task may change.

```sh
uv run --locked --script <skill-dir>/scripts/tree_snapshot.py compare --root REPO --before FILE --permit PATH...
```

| Outcome | Exit | Meaning | Next action |
| --- | --- | --- | --- |
| `CAPTURED` | 0 | The file holds the starting state. | Start the edits. |
| `UNCHANGED` | 0 | No path changed since the capture. | Continue. |
| `WITHIN_GRANT` | 0 | Each changed path is permitted. | Review the diff, then stage by path. |
| `OUTSIDE_GRANT` | 1 | A path with `"permitted": false` changed. | Do not stage it. Find the cause before you restore anything. |
| `HISTORY_REWRITTEN` | 1 | The captured commit is not an ancestor of HEAD. | Find the operation that moved HEAD in the reflog. |
| Any other type | 2 | The evidence is missing or unusable. | Read `detail` and correct the named cause. Do not treat the result as a pass. |

`recorded_since` lists user changes that kept their bytes but were staged or committed after the capture.
Confirm that the user asked for that.

Decide these points yourself:

- Which paths the request permits. Never widen `--permit` to make the result pass.
- Who made a change. The user can edit the tree while you work.
- Whether ignored files matter. The script does not compare them, also if a new ignore rule hides them.
- Whether line endings, clean filters, file modes, or letter case matter where Git's configuration ignores them.
