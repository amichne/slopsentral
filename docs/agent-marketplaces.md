# Which plugins do I need?

You could install all five. Each one adds skill descriptions that your agent reads when it decides what to do, so start with the ones that match your work.

## Select capabilities

| Your work | Install |
| --- | --- |
| Any code | `software-engineering` |
| Kotlin or Gradle | `software-engineering` and `kotlin-engineering` |
| An IntelliJ plugin | Those two and `intellij-plugin-development` |
| Scripts, schemas, OpenAPI, Pkl, or skills | `software-engineering` and `developer-tooling` |
| Documentation alone | `repository-knowledge` |

The [installation catalog](../source/INSTALLATION.md) lists what each plugin holds and what it leaves out.
A plugin supplies procedures and resources. Selection grants no authority to publish or change personal configuration.

Name your choice for the host you use:

```sh
slopsentral install --host codex --plugin software-engineering --plugin kotlin-engineering
slopsentral install --host copilot --plugin software-engineering
```

These commands change the selected host's configuration.
If an agent runs them for you, ask it for the installation explicitly.
The [install guide](cli-install.md) covers prerequisites, updates, and removal.

## Sources and entry points

Each host reads its plugins from its own place:

| Consumer | Source | Entry point |
| --- | --- | --- |
| Codex | `amichne/slopsentral`, `harness/codex` | `.agents/plugins/marketplace.json` |
| GitHub Copilot | `amichne/slopsentral` | `.github/plugin/marketplace.json` |
| Amp | Stable release archive or `harness/amp` | Complete `.amp/plugins/<plugin>/` directories |
| Pi | Qualified stable release | Native aggregate package |
| Claude Code | `amichne/slopsentral`, `harness/claude` | `.claude-plugin/marketplace.json` |
| Claude account | `amichne/slopsentral` | `.claude-plugin/marketplace.json` on `main` |
| Codex with Worktrunk | `max-sixty/worktrunk` | Upstream `.agents/plugins/marketplace.json` |

The [Slopsentral command](cli-install.md) preserves recognized Codex, Copilot, and Claude Code sources.
An unknown source named `slopsentral` stops an operation.
Provider branches advance. A recorded commit identifies the exact provider bytes.
Stable release archives keep their published versions.

## Add the marketplace in Claude

Claude on the web, Claude Desktop, and Claude Code accept the repository name as a marketplace.
The [default-branch catalog](../.claude-plugin/marketplace.json) lists the plugins and gets each bundle from `harness/claude`.

1. Open [Customize](https://claude.ai/customize) and select the **Plugins** tab.
2. Select **Add**, then **Add marketplace**.
3. Select **Add from a repository** and enter `amichne/slopsentral`.
4. Add the plugins you need.

Plugins that you add to your Claude account also sync to Claude Code.
If Claude Code already has a Slopsentral registration, use one of the two sources to avoid duplicate plugins.

## Install in Claude Code

Use the Slopsentral command:

```sh
slopsentral install --host claude --plugin software-engineering
slopsentral update --host claude --all
```

Or register the published branch and select a plugin natively:

```sh
claude plugin marketplace add 'https://github.com/amichne/slopsentral.git#harness/claude'
claude plugin install software-engineering@slopsentral
claude plugin list
```

If you use a previous marketplace, verify the replacement before removing the former registration.
The short form `claude plugin marketplace add amichne/slopsentral` installs the same bundles.
The Slopsentral command rejects that registration, because it manages only `harness/claude`.
Start a fresh Claude Code session to load the plugin.

## Qualify an APM installation

The [APM guide](apm-qualification.md) records complete-bundle transport through APM 0.35.0 and Codex 0.163.0 on macOS arm64.
Its isolated checks cover installed contents, direct context execution, admission refusals, and ownership-safe cleanup.
Automatic hook delivery and model behavior remain untested.
The loose Copilot conversion fails the executable control.

## Add Worktrunk when requested

Examine the configured marketplace before an installation:

```sh
codex plugin marketplace list --json
```

If the upstream marketplace is absent, add it:

```sh
codex plugin marketplace add max-sixty/worktrunk
codex plugin add worktrunk@worktrunk --json
codex --disable remote_plugin plugin list --json
```

Without `--disable remote_plugin`, the list command downloads Codex's remote plugin catalog when that cache expires, which can take minutes.

Keep a matching existing source. Install the `wt` executable separately.
Use [Worktrunk automation](worktrunk-automation.md) for project commands and their limits.
A new host session must discover the plugin. Inventory alone proves neither hook delivery nor model behavior.

## Source evidence

[Host selection](../tools/slopsentral.py) owns marketplace reconciliation.
[Publication](../.github/workflows/publish-harnesses.yml) owns provider branches.
The [host-command tests](../tools/python_checks/test_slopsentral.py) cover recognized sources, conflicts, and disabled choices.
The historical Worktrunk review used `dea4029c593a89a39fb141da9d0849e4d10dae19` on 2026-10-06.
That record does not identify a current installation.
