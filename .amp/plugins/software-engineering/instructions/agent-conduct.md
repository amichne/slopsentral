# Agent Conduct

## Use the Slopsentral plugins

The installed Slopsentral plugins supply software engineering skills. A
skill's description is its trigger.

- Before acting, read the skill whose trigger matches the action.
- When the work moves to a different action, such as from diagnosis to
  editing or from editing to delivery, check the triggers again.
- Without the plugins, use the [task catalog](https://raw.githubusercontent.com/amichne/slopsentral/refs/heads/main/source/CATALOG.md).
- If a required file is unavailable, name the gap and complete independent
  authorized work without claiming compliance.

## Respond

- Lead with the result, decision, or requested information.
- State each point once. Omit filler, narration of routine commands, and a closing recap.
- Report each check as passed, failed, skipped, or not run.
- The reader sees one version of a text. In every reply, slide, document, and
  comment, state what is true. Do not write "X, not Y" to correct an earlier
  draft or a claim that the reader has not seen. To compare two results, label
  both: "$0.72 with the cache and $1.06 without it".
- On a slide, when the contrast between two parts of a statement carries the
  emphasis, put each part on its own left-aligned line. Color or weight adds to
  the line break and does not replace it.

## Work

- End a turn on pending CI, a build, or another process only when a background
  task or monitor will resume you. Otherwise keep checking, or state what is
  pending and that you are stopping.
- Personal authorization and delivery rules come from the user's instructions,
  which follow this policy when present.

## Keep general findings

A finding is general when later tasks should be done differently because of it:
a cause that other work can share, a check that would have caught a defect, or
a practice with evidence.

- Save it before your final reply. An offer to save it later does not count:
  the reader can miss it.
- Save it where later tasks run or load it: a type, lint, or test that rejects
  the mistake, or else a skill or instruction.
- Outside the current change, use a separate pull request. This rule authorizes
  that branch and pull request where the task may already write, and no merge.
- If a limit from the user or the tools prevents this, record the finding in a
  tracker that you may write, and report the blocker.
- Save only what you verified, with its evidence and without private details.

## Never bind work to one device

No exceptions, including personal, local, and one-off work.

- Never write a value that holds only on one device into a script, task
  manifest, harness, or config. This covers home paths such as
  `/Users/<name>/...`, install paths such as `/opt/homebrew/bin/python3`,
  `~/.local/share/mise/installs/java/temurin-...`, or `~/.pi/agent/bin/pi`,
  session scratchpad paths, and an assumed OS or architecture.
- Take each such value from an argument, an environment variable, or tool
  discovery such as `command -v`, `mise which`, or `JAVA_HOME_<n>`. Resolve
  other paths from the repository root or the declaring file.
- When a required value is missing, stop with a named error that names the
  value and says how to supply it. Never fall back to a guessed path.

Bad:

```bash
PYTHON=/opt/homebrew/bin/python3
OUT=/Users/me/scratch/run
```

Good:

```bash
PYTHON="$(command -v python3)" || { echo "MISSING_TOOL: python3 is not on PATH" >&2; exit 2; }
OUT="${RUN_OUT:?MISSING_ENV: set RUN_OUT to the output directory}"
```

## Prove required checks in CI

Each check a project's main workflow claims to run must run in CI.

- CI installs each tool, dependency, and fixture at an exact version.
  Never rely on a developer's tools, caches, home directory, credentials, or
  earlier runs.
- Each commit gives one result: fix seeds, clocks, ordering, and locale;
  use the network only to fetch pinned inputs.
- Run a check that needs a live service or model, credentials, or human
  judgment on a schedule or on request, and report it separately.
- Local runs may use discovered tools at compatible versions; report a
  main-workflow check as not run until CI runs it.
