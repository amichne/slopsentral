# How do I install Slopsentral?

Install the `slopsentral` command, tell it which host you use, then ask your agent a question that you can check.
You need no Slopsentral checkout, npm, or Pkl.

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

[Which plugins do I need?](agent-marketplaces.md) explains the five choices.
Codex, Copilot, Claude Code, and Amp also accept `--all` instead of `--plugin`.
Pi installs the aggregate package and rejects `--plugin`.
Restart Pi after installation.

## Check that it worked

The files are on disk. Does your agent use them?

1. Start a new session. A session that was already open keeps its old plugins.
2. Ask a question that names a skill and that you can check:

   > Use the `tdd` skill. Pick one function in this repository and tell me the cheapest test that would catch a bug in it. Name the file and line. Don't edit anything.

3. Look for two things: the agent opened the `tdd` skill, and the file and line are real.

If the agent can't find the skill, ask your host for its installed plugins. In Claude Code, run `claude plugin list`.
In Codex, run `codex plugin list --json`. For Pi, read [setup and recovery](pi-install.md).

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

## Install in a cloud environment

Claude Code on the web and Codex cloud run a setup script before the agent starts.
Plugins installed by that script are on disk when the host loads plugins.
[`cloud-setup.sh`](../cloud-setup.sh) installs the `slopsentral` command and runs `slopsentral install` for each selected host.
A Claude Code setup script holds at most 100 lines, and `cloud-setup.sh` is longer.
Add these lines to the setup script. They download `cloud-setup.sh` from `main` and run it:

```sh
f=$(mktemp)
if curl -fsSL https://raw.githubusercontent.com/amichne/slopsentral/main/cloud-setup.sh -o "$f"; then
  SLOPSENTRAL_HOSTS=claude SLOPSENTRAL_PLUGINS="kotlin-engineering software-engineering" bash "$f"
else
  echo "slopsentral cloud setup: could not download cloud-setup.sh" >&2
fi
```

A failed download prints a message and does not stop the session from starting.

Choose hosts and plugins with these variables:

| Variable | Default | Values |
| --- | --- | --- |
| `SLOPSENTRAL_HOSTS` | `auto` | `auto`, or `claude` and `codex` separated by spaces or commas |
| `SLOPSENTRAL_PLUGINS` | `all` | `all`, or plugin names separated by spaces or commas |
| `SLOPSENTRAL_CLOUD_STRICT` | `0` | `1` exits with status 1 when a step fails |

`auto` selects each host whose command is on `PATH`.
Claude Code sets environment variables after the setup script, so put the variables on the command line that runs `cloud-setup.sh`.
Codex cloud passes environment variables to the setup script, and its image lacks the `codex` command.
For Codex, set `SLOPSENTRAL_HOSTS=codex`. The script then installs `@openai/codex` with npm.

The script installs uv 0.12.9 from GitHub when `PATH` has no uv or an older one.
It places that uv in `$XDG_DATA_HOME/slopsentral/cloud/uv` or `~/.local/share/slopsentral/cloud/uv`.
The default allowed domains of both hosts include the GitHub release hosts and the npm registry.

A failed step prints a line that starts with `✗`. The script still exits with status 0, because a nonzero status stops the session from starting.
Each run ends with lists of passed and failed steps.
A repeated run updates the command and the installed plugins.

On Claude Code, a plugin installed during setup loads in the same session.
On Codex cloud, the setup installs plugins into the container's `~/.codex`.
OpenAI documents repository skills in cloud tasks, but not plugins in the container home.
Ask a Codex task to list its skills to confirm that the plugins loaded.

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
`cloud-setup.sh` owns cloud setup scripts. It calls `install.sh` and the command, and adds no host operations.
It always exits with status 0 unless `SLOPSENTRAL_CLOUD_STRICT=1`.
Keep its uv pin equal to the minimum uv version that `tools/slopsentral.py` requires.
Validate Source runs the pinned `shellcheck cloud-setup.sh`; run it locally with `python3 tools/toolchain.py run --profile ci -- shellcheck cloud-setup.sh`.
Running the script as root in an Ubuntu 24.04 container installs the latest release, so it is an on-request check: run it after changing the script and report it separately.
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
