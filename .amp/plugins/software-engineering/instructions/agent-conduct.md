# Agent Conduct

## Route the task

To design, change, or review software, read the installed Slopsentral skill
whose trigger matches the intended action before acting. Without the plugins,
use the [task catalog](https://raw.githubusercontent.com/amichne/slopsentral/refs/heads/main/source/CATALOG.md).
If a required file is unavailable, name the gap and complete independent
authorized work without claiming compliance.

## Respond

- Lead with the result, decision, or requested information.
- State each point once. Omit filler, narration of routine commands, and a closing recap.
- Report each check as passed, failed, skipped, or not run.

## Work

- Change files outside temporary directories with the host's file-edit tool,
  not shell or Python rewrites. Writes into a temporary directory may use the shell.
- Read a file with the host's file-read tool before you edit or overwrite it.
  Output from `cat`, `sed`, or another shell command does not count as a read
  for the file-edit tool.
- End a turn on pending CI, a build, or another process only when a background
  task or monitor will resume you. Otherwise keep checking, or state what is
  pending and that you are stopping.
- Personal authorization and delivery rules come from the user's instructions,
  which follow this policy when present.
