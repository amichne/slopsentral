# Choose a marketplace

Use the host marketplace for plugin selection. Keep authored source, published provider output, and installed caches separate.
The [installation catalog](../source/INSTALLATION.md) lists the current plugins and their canonical assets.
The [source-ownership concept](../openwiki/concepts/source-ownership.md) explains that relationship.

## Sources and entry points

| Consumer | Source | Entry point |
| --- | --- | --- |
| Codex | `amichne/slopsentral`, `harness/codex` | `.agents/plugins/marketplace.json` |
| GitHub Copilot | `amichne/slopsentral` | `.github/plugin/marketplace.json` |
| Amp | Stable release archive or `harness/amp` | Complete `.amp/plugins/<plugin>/` directories |
| Pi | Qualified stable release | Native aggregate package |
| Claude Code | `amichne/slopsentral`, `harness/claude` | `.claude-plugin/marketplace.json` |
| Codex with Worktrunk | `max-sixty/worktrunk` | Upstream `.agents/plugins/marketplace.json` |

The [Slopsentral command](cli-install.md) preserves recognized Codex, Copilot, and Claude Code sources.
An unknown source named `slopsentral` stops an operation.
Provider branches advance. A recorded commit identifies the exact provider bytes.
Stable release archives keep their published versions.

## Select capabilities

Start with Software Engineering. Add Kotlin Engineering for Kotlin work.
Add another specialty for a concrete task.
A plugin supplies procedures and resources. Selection grants no authority to publish or change personal configuration.

For the supported host installer, use explicit selections:

```sh
slopsentral install --host codex --plugin software-engineering --plugin kotlin-engineering
slopsentral install --host copilot --plugin software-engineering
```

These commands change the selected host configuration. They need an authorized installation task.
Use the [command guide](cli-install.md) for prerequisites, updates, and removal.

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
