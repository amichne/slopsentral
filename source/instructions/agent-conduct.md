# Agent Conduct

## Use the Slopsentral plugins

The installed Slopsentral plugins supply software engineering skills. A
skill's description is its trigger.

- Before acting, read the skill whose trigger matches the action.
- When the work moves to a different action, check the triggers again.
- Without the plugins, use the [task catalog](https://raw.githubusercontent.com/amichne/slopsentral/refs/heads/main/source/CATALOG.md).
- If a required file is unavailable, name the gap and complete independent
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

No exceptions, including personal, local, and one-off work.

- Never write a value that holds only on one device into a script, task
  manifest, harness, or config. This covers home paths such as
  `/Users/<name>/...`, install paths such as `/opt/homebrew/bin/python3`,
  session scratchpad paths, and an assumed OS or architecture.
- Take each such value from an argument, an environment variable, or tool
  discovery such as `command -v` or `mise which`. Resolve other paths from
  the repository root or the declaring file.
- When a required value is missing, stop with a named error that names the
  value and says how to supply it. Never fall back to a guessed path.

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
