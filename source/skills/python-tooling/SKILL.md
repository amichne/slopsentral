---
name: "python-tooling"
description: "Create, change, or verify Python automation, portable uv scripts, setup tools, and process adapters. Use before choosing execution, dependencies, or command packaging. Explaining existing code alone does not require scaffolding or installation."
---

# Python Tooling

Write automation in Python. Prefer the standard library for small commands.
An existing language toolchain keeps its code; a helper that assembles HTML or
validates JavaScript-ecosystem contracts may use Node.js.
For distributed tools, keep dependency locks and use the available uv. Declare
`required-version = ">=VERSION"` only when a required feature establishes a minimum.
Keep exact development or CI pins in maintainer tooling.
Give public commands executable names without file extensions. Put them on `PATH`.
Keep the `.py` suffix for Python modules. A skill-bundled script that callers
run by path is not a public command and may keep its suffix.
Commit each portable uv script with its adjacent lockfile.
Run portable uv scripts with `uv run --locked --script`.

## Workflow

1. Inspect the existing automation owner, callers, toolchain, and checks.
   When that owner meets the task, extend it and preserve its execution contract.
   For explanation or verification alone, inspect or exercise the existing path
   without creating a project.
2. For a command change, name the legal inputs, outputs, and failures.
   Define one check for a valid input and one for the nearest invalid input.
3. When adding or changing a portable command, read
   [the standalone example](assets/standalone.py) and the
   [Python limits](references/boundaries.md) before choosing its execution model.
   Use PEP 723 to declare its Python range, direct dependencies, and index.
   Use `dependencies = []` for a standard-library script.
   Use `uv.toml` for project configuration.
   Before creating or refreshing a lock, read [the toolchain reference](references/toolchain.md)
   to decide which index the lock may name. Never copy an index or mirror URL
   from the environment into a file you will publish.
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

When selecting indexes or certificates, preparing the development environment,
or configuring editor commands, read [the toolchain reference](references/toolchain.md).
When adding or upgrading a dependency, refreshing a lock, or publishing one, read
[the supply-chain checks](references/supply-chain.md).
When changed domain logic in a project layout needs evidence that its tests
constrain it, read [mutation testing](references/mutation-testing.md).
