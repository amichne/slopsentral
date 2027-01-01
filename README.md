# What you get

Slopsentral gives your coding agent reusable engineering procedures, specialized agents, and selected hooks.
Five plugins group those capabilities for Claude Code, Codex, GitHub Copilot, Amp, and Pi.

[How to install](docs/cli-install.md) · [Key aspects of the codebase](docs/codebase.md) · [Developer docs](docs/developers/contribute.md)

## Choose your plugins

Start with `software-engineering` for code work.
Add a specialty when the task needs it.
For documentation alone, select `repository-knowledge`.

| Plugin | What it supplies |
| --- | --- |
| `software-engineering` | Parallel agents, invariant design, tests, Python automation, Git, pull requests, issues, and CI |
| `kotlin-engineering` | Kotlin design and review, application libraries, compiler proofs, and Gradle performance |
| `intellij-plugin-development` | Plugin delivery, PSI, indexes, platform tests, and IDE diagnostics |
| `developer-tooling` | CLIs, schemas, OpenAPI, Pkl, language servers, structural search, and agent resources |
| `repository-knowledge` | AGENTS.md claims pinned to source evidence, technical documents, glossaries, and prose assessment |

The [installation catalog](source/INSTALLATION.md) lists each plugin's exact skills and shared assets.

## Use the capabilities

Describe the task to your agent.
The installed plugins make their skills available for that task.
Skills supply procedures and references. Agents take individual assignments.
Selected hooks supply context or examine configured events.
Host support differs, as the [codebase guide](docs/codebase.md#host-support) describes.

Software Engineering includes the shared engineering baseline and a guard that denies file edits to paths that Git attributes mark as generated.
The other four plugins add no hooks.

Installation makes these capabilities available.
A live host session supplies evidence that the host discovers and uses them.
Installation grants no permission to publish, deploy, or change personal configuration.

## Split a task across agents

Use the [parallel-tracks skill](source/skills/parallel-tracks/SKILL.md) in Software Engineering.
Ask for a plan, a read-only survey or implementation.
For example, start with this request.

> Dispatch two readers to trace a proposed field rename. Check the producer and installed consumers independently. Group the findings by version and propose file ownership. Stop before edits.

The parent keeps the contract decision, shared files and combined checks.
An `impact-scout` traces one question. A `slice-owner` changes one behavior and its tests.
A `proof-reviewer` checks the weakest claim against the required build.
A `delivery-steward` carries a finished commit to the pull request state that you authorize.
See [how to dispatch on your host](docs/developers/procedures.md#dispatch-parallel-work).

## Develop Slopsentral

Read [key aspects of the codebase](docs/codebase.md) for ownership and the path from source to installed plugins.
Use the [developer guide](docs/developers/contribute.md) for checkout setup and change-specific gates.
From a prepared checkout, install the command with `python3 tools/toolchain.py run -- uv run --locked --script tools/slopsentral.py self install`.
Read these same pages on the [public site](https://slopsentral.michne.com).
