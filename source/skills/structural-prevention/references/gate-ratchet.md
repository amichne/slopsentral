# Gate ratchet

Use this when a build must not become weaker. The
[command](../scripts/gate_ratchet.py) records which stage of your build catches
each prohibited program. It fails when a change makes a stage miss a program
that the target branch caught there, or catch it later. It uses the programs and
the probe of the [build rules](build-rules.md).

## Set it up

1. Copy `rules.json` and the directory of your language from
   [the assets](../assets/build-rules/rules.json) into one directory, such as
   `config/build-rules`. Add a prohibited program for each defect that you fix.
   When a check scans the whole repository, exclude only the `reject` directory from it.
2. Write `gates.json` in that directory. A gate is one source root and the
   commands that read it. Give the stages from left to right: `TYPES`, `STATIC`,
   `BUILD_GRAPH`, `TEST`.

```json
{
  "schema_version": 1,
  "gates": {
    "library": {
      "language": "kotlin",
      "source_root": "lib/src/main/kotlin",
      "stages": [
        {"stage": "TYPES", "command": ["./gradlew", ":lib:compileKotlin"]},
        {"stage": "STATIC", "command": ["./gradlew", ":lib:detektMain"]}
      ]
    }
  }
}
```

   When many modules use one build configuration, probe one of them. Add
   `"same_build": ["modules/**/src/main/**"]` to its gate, with a Git glob for the
   others. For files that no build compiles, such as test data, add
   `"not_source": ["fixtures/**"]` beside `gates`.

3. From the repository root, write the first record and commit it. Replace
   `<skill-dir>` with this skill's installed directory.

```sh
uv run --locked --script <skill-dir>/scripts/gate_ratchet.py adopt --directory config/build-rules
```

4. Run the check in CI, with enough Git history to find the merge base. Use
   copies of `gate_ratchet.py`, `build_rules.py` and their locks from the target
   branch, so that a change cannot weaken the ratchet that examines it.

```sh
uv run --locked --script <skill-dir>/scripts/gate_ratchet.py check \
  --directory config/build-rules --since origin/main
```

`adopt` adds `caught`, the stage of each program, and `unread`, the tracked files
of the language that no source root or glob contains. `NEVER` marks a known gap. A
new gate has no `caught`, so run `adopt` again for it.

## Outcomes

| Outcome | Exit | Next action |
| --- | --- | --- |
| `HELD` | 0 | Continue. `never_caught` names the known gaps |
| `ADOPTED` | 0 | Commit `gates.json` |
| `MOVED_BACK` | 1 | Correct each entry in `problems` |
| `CONTROL_FAILED` | 2 | Repair the build: it must pass with only legal programs |
| `INVALID_RECORD`, `INVALID_RULES`, `GIT_FAILED`, other | 2 | Correct what `detail` names |

| Problem | Cause | Next action |
| --- | --- | --- |
| `MOVED_RIGHT` | A program is caught later, or never | Restore the check. A new record does not remove this problem |
| `PROGRAM_CHANGED` | A program of the target branch is deleted or different | Restore it. Put a new form in a new file |
| `WRONG_RECORD` | The record differs from the measurement | Write the stage that `detail` gives |
| `GATE_REMOVED`, `ROOT_CHANGED` | A gate is absent or reads another root | Restore the gate |
| `NOT_READ` | A new file is outside every gate | Add its root to a gate, or a glob for it |
| `UNREAD_GROWTH`, `STALE_UNREAD` | `unread` has a new or old entry | Remove the entry |
| `NO_EVIDENCE` | A withdrawn rule has no proof | Give a new legal program |

The programs of the target branch must stay as they are, also when the checks
still catch them. Without a program, no later change can fail on it. The check
also tries each stage before the recorded one. When an earlier stage starts to
catch a program, record that stage, so that a later change cannot lose the gain.

## Withdraw a rule

This is the only way to remove a program. Withdraw a rule only when it rejects
legal code. Add that code to the `accept`
directory. In the gate, map the prohibited program to it:
`"withdrawn": {"CatchAll.kt": "LegalElse.kt"}`. The build must now accept the
legal program, and the target branch must not have it.

## Open routes

- The command trusts the name of a stage. A test command with the name `TYPES`
  passes. Review each change to `gates.json`.
- It trusts `same_build` and `not_source`. A module that these globs contain can
  have weaker settings. Give each module its settings from one place, and review
  each change to a glob.
- It trusts the reason in `rules.json` when the program is the same, because a
  tool can change its messages. Review each change to a reason.
- It does not confirm that the old build rejected the legal program of a
  withdrawn rule.
- It knows only the defects that have a program.
- It writes programs into each source root. It does not show that a command
  reads each old file there, such as a file that the configuration excludes.
