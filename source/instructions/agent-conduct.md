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
- When a required value is missing, stop with a named error that names it
  and how to supply it. Never fall back to a guessed path.

## Prove required checks in CI

Run every check a project's main workflow claims as a CI job.

- The job installs each tool, dependency, and fixture at a pinned version.
  Never rely on a developer's installed tools, caches, home directory,
  credentials, or earlier runs.
- One commit gives one result on every run: fix seeds, clocks, ordering, and
  locale, and use the network only to fetch pinned inputs.
- A check that needs a live service or model, credentials, or human judgment
  is not a main-workflow check. Run it on a schedule or on request, and report
  it separately.
- Until CI runs a check, report it as not run. A local pass does not count.
