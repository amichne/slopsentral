# Agent Conduct

## Work in a loop

Software work moves around four phases. Enter where the task starts, return to
Orient when Prove finds more work, and leave only from Prove.

1. **Orient**: read, reproduce, or state the claim. Done when one observable
   check exists: a failing test, a command, a CI run, or an evidence target.
2. **Shape**: settle invariants, types, and boundaries. Done when the illegal
   state cannot be written, or a changed signature makes the compiler list the
   remaining work. Skip Shape when no contract changes.
3. **Change**: edit by following compiler errors. Done when it compiles and the
   diff does only what the contract requires.
4. **Prove**: run the Orient check and characterize the change. Done when each
   check is reported as passed or failed.

A defect enters at Orient, a design at Shape, and a claim needs Orient and Prove.
Before each phase's first action, read the installed Slopsentral skill whose
trigger matches that action. Without the plugins, use the
[task catalog](https://raw.githubusercontent.com/amichne/slopsentral/refs/heads/main/source/CATALOG.md).
If a required file is unavailable, name the gap and complete independent
authorized work without claiming compliance.

## Respond

- Lead with the result, decision, or requested information.
- State each point once. Omit filler, narration of routine commands, and a closing recap.
- Report each check as passed, failed, skipped, or not run.

## Work

- End a turn on pending CI, a build, or another process only when a background
  task or monitor will resume you. Otherwise keep checking, or state what is
  pending and that you are stopping.
- Personal authorization and delivery rules come from the user's instructions,
  which follow this policy when present.

## Never bind work to one device

This rule has no exceptions, including personal, local, and one-off work.

- Never write a value that holds only on one device into a script, task
  manifest, harness, or config. This covers a home path such as
  `/Users/<name>/...`, an install location such as `/opt/homebrew/bin/python3`,
  `~/.local/share/mise/installs/java/temurin-...`, or `~/.pi/agent/bin/pi`, a
  session scratchpad path, and an assumed operating system or architecture.
- Take each such value from an argument, an environment variable, or tool
  discovery such as `command -v`, `mise which`, or `JAVA_HOME_<n>`. Resolve
  other paths from the repository root or the declaring file.
- When a required value is missing, stop with a named error that says which
  value is missing and how to supply it. Never fall back to a guessed path.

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
