# How to install

Install the `slopsentral` command, then select your host and plugins.
Consumers need no Slopsentral checkout, npm, or Pkl.

## Prerequisites

Use macOS or Linux for the shell bootstrap.
The command needs uv and Python 3.12 or 3.13.
The bootstrap installs pinned uv when it is absent. uv can download Python.
The bootstrap and shared command prefer a signed-in GitHub CLI for Slopsentral releases.
If `gh` is absent or requests login, they use curl. The uv bootstrap uses curl.
If an existing uv is too old, update it before installation.
For guided setup, install Charm Gum on `PATH`. On macOS, run `brew install gum`.
On Linux, use [Gum's installation guide](https://github.com/charmbracelet/gum#installation).
Commands with an explicit host and plugin selection work without Gum.

Install your coding host first.
Codex, Copilot, and Claude Code need their CLI commands on `PATH`.
Pi needs its command, Node.js 22.19 or later, curl, and system tar.

## Install

Run the bootstrap from a release that includes the command assets:

```sh
bash -o pipefail -c 'curl -fsSL https://github.com/amichne/slopsentral/releases/latest/download/install.sh | sh'
```

If `~/.local/bin` is absent from `PATH`, add it:

```sh
export PATH="$HOME/.local/bin:$PATH"
```

Start guided setup:

```sh
slopsentral setup
```

Choose an action. Press `x` to select each host, then press Enter.
Review the summary and choose Yes to start.
Use `slopsentral install` or `slopsentral update` to go straight to host selection.
For selected plugins, use an explicit command instead:

```sh
slopsentral install --host codex --plugin software-engineering --plugin kotlin-engineering
slopsentral install --host copilot --plugin software-engineering
slopsentral install --host claude --all
slopsentral install --host amp --plugin developer-tooling
slopsentral install --host pi
```

[What you get](../README.md) explains the five choices.
Codex, Copilot, Claude Code, and Amp also accept `--all` instead of `--plugin`.
Pi installs the aggregate package and rejects `--plugin`.
Restart Pi after installation.

## Update or remove

Use the same host and plugin selection:

```sh
slopsentral update --host codex --plugin software-engineering
slopsentral remove --host codex --plugin software-engineering
slopsentral self update
slopsentral self remove
```

Replace `codex` with `copilot`, `claude`, or `amp` for those hosts.
Claude Code changes an installed plugin only when a release raises its version.
For Pi, use `slopsentral update --host pi` or `slopsentral remove --host pi`.
Self-removal preserves installed host plugins.

## Special cases

Use the [command reference](cli-reference.md) for automation, versions, selector controls, failures, and the Kotlin layout detector.
Use [Pi setup and recovery](pi-install.md) for project scope, direct bootstrap, and rollback.
Use [checkout setup](developers/contribute.md#prepare-a-checkout) to install from source.

The command uses native Codex, Copilot, and Claude Code operations, managed Amp links, and the native Pi installer.
Installation does not prove that a host discovers or uses the installed instructions.

## Maintainer change contract

Read this section when changing the implementation or packaging of this owner.
Consumer installation alone does not require a source rewrite.

`install.sh` owns the minimal shell bootstrap for the `slopsentral` command.
It downloads pinned uv only when `uv` is absent from `PATH`.
`tools/slopsentral.py` owns the locked Python command and its installation, update, and removal operations.
The checkout launcher for `slopsentral audit` uses `uv.toml` and `.python-version`.
The installed launcher runs the audit with `uv run --no-project`.
Explicit host operations use `--host`.
Codex, Copilot, Claude Code, and Amp accept `--plugin` selections or `--all` for installation and updates.
`slopsentral setup` selects a bulk action and harnesses interactively.
Install and update without a host open the Gum selector. Guided removal asks for a host and its installed plugins.
Use native Codex, Copilot, and Claude Code commands for their host configuration.
Claude Code registrations use `harness/claude`.
Amp uses managed links to release archives. Pi delegates to `tools/setup-pi.mts`.
`tools/setup_assets.py` keeps the bootstrap, Python script, lock, and setup receipt.
`source/schemas/pi/setup.schema.json` owns the receipt contract.
Keep historical two-file, five-file, and seven-file inventories valid.
The nine-file inventory includes the two audit modules.
The command bundles the canonical Kotlin detector and its lock from `source/hooks/`.
Keep layout findings advisory. Inspection failures must return a nonzero status.
Reject partial inventories and duplicate filenames.
Keep upload and download lists in `.github/workflows/release-pi.yml` synchronized with that inventory.
Preserve edited managed files, foreign paths, and disabled plugin choices.
Keep installed copies and cached archives outside authored source.
Report each slow step through `step()` on a terminal stderr. Keep stdout as one JSON result.
Cache release assets only by the digest that fresh release metadata names.
Run `uv run --locked pytest tools/python_checks/test_slopsentral.py tools/python_checks/test_setup_assets.py` after command changes.
The [command guide](cli-install.md) describes installation from source and published assets.
