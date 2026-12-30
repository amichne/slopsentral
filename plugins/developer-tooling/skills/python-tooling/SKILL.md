---
name: "python-tooling"
description: "Create, change, or verify a Python project: scaffold, package layout, development environment, strict types, Ruff, pytest, or mutation tests. Use portable-scripts for one standalone script. Explaining existing code alone does not require scaffolding or installation."
---

# Python Tooling

Give a Python project one owner, one locked development environment, and strict checks.
`portable-scripts` owns a single standalone script: its PEP 723 header, its adjacent
lock, its registry, and its atomic writes. Use it for each such script in a project.
An existing language toolchain keeps its code; a helper that assembles HTML or
validates JavaScript-ecosystem contracts may use Node.js.
Keep exact development or CI pins in maintainer tooling.
Give public commands executable names without file extensions. Put them on `PATH`.
Keep the `.py` suffix for Python modules.

## Workflow

1. Inspect the existing project owner, callers, toolchain, and checks.
   When that owner meets the task, extend it and preserve its execution contract.
   For explanation or verification alone, inspect or exercise the existing path
   without creating a project.
2. For a command change, name the legal inputs, outputs, and failures.
   Define one check for a valid input and one for the nearest invalid input.
3. Before you change types, failures, adapters, or tests, read the
   [Python limits](references/boundaries.md) and
   [the typed example](assets/standalone.py). Use `uv.toml` for project configuration.
4. Only when the task needs a new project and no existing owner meets its
   contract, run `<skill-dir>/scripts/python-scaffold --out PATH`, where
   `<skill-dir>` is this skill's installed directory.
   Review `uv.toml` and the setup script, then run `bin/automation-setup` from the
   new project to prepare the development environment and run its checks.
5. Use strict Pyrefly with 100% type coverage, Ruff, and pytest for the changed
   Python surface. A project that already configures another checker keeps it.
   Use the Pyrefly language server for source navigation when the host provides it.
   Use LibCST for edits that must preserve Python syntax and formatting.
6. Exercise the actual public command. For the scaffold's example, use
   `bin/text-summary PATH`.
   Call the command from another directory after you put the project `bin` on `PATH`.
   Use an input path with spaces and shell metacharacters.
   Examine the exit status for a missing input.
   Pass subprocess arguments as a list.

## Completion

Report the checks and which host interfaces they exercised.
Keep the public command's runtime small. Keep development tools in the development environment.
Use a small launcher when the host needs one. Keep business logic and setup in Python.

When configuring uv, preparing the development environment, or configuring editor
commands, read [the toolchain reference](references/toolchain.md).
When adding or upgrading a dependency, refreshing a lock, or publishing one, read
[the supply-chain checks](references/supply-chain.md).
When changed domain logic in a project layout needs evidence that its tests
constrain it, read [mutation testing](references/mutation-testing.md).
