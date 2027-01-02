# Slopsentral

Slopsentral gives your coding agent a way of working: write the check first, reproduce before you repair, and let the compiler reject mistakes.
You describe the outcome. The agent selects the procedure.

It works with Claude Code, Codex, GitHub Copilot, Amp, and Pi.

[Install](docs/cli-install.md) · [What ships and when to expect it](docs/capabilities.md) · [Principles](docs/principles.md) · [Evidence](docs/evidence.md)

## Start

```sh
bash -o pipefail -c 'curl -fsSL https://github.com/amichne/slopsentral/releases/latest/download/install.sh | sh'
export PATH="$HOME/.local/bin:$PATH"
slopsentral install --host claude --plugin software-engineering
```

Use `codex`, `copilot`, or `amp` for those hosts. For Pi, use `slopsentral install --host pi`.
Start a new session, then ask for a real change. For example:

> Orders with no items crash the export. Reproduce the crash first, then fix it.

## Choose your plugins

Start with Software Engineering. Add a specialty when your work needs it.

| Plugin | Add it for |
| --- | --- |
| `software-engineering` | All code work: design, tests, Git, pull requests, CI, and parallel agents |
| `kotlin-engineering` | Kotlin design and review, compiler proofs, and Gradle performance |
| `intellij-plugin-development` | IntelliJ plugins: PSI, indexes, platform tests, and IDE diagnostics |
| `developer-tooling` | CLIs, schemas, OpenAPI, Pkl, Python tools, and your own skills and agents |
| `repository-knowledge` | Documentation whose facts are checked against the source |

## What changes in your sessions

- **Each session starts with shared rules** for conduct and type design. You can [add your own](docs/capabilities.md#your-own-rules).
- **Some edits are refused.** A file that Git marks as generated cannot be edited by hand. The agent must change its source.
- **Some calls stop one time.** The agent reads the matching procedure, then repeats the call.
- **Codex asks you to trust the hooks** after the installation [and after each update](docs/cli-install.md#trust-the-hooks-in-codex). Until you do, they do not run.

The refusals and the single stop apply in Claude Code, Codex, and GitHub Copilot.
Installation gives the agent no permission to publish, deploy, or change your personal configuration.

## How one definition reaches five hosts

Each skill, agent, and hook has one definition in `source/`.
[xchg](https://github.com/amichne/xchg) builds the plugins that we publish for all five hosts from that definition.
Hosts differ in what they can run. For example, Amp runs no hooks.
The xchg documentation explains how a conversion works.

## Change Slopsentral

The [contributor guide](guidance/contribute.md) starts with the checkout.
To move a marketplace to another host, use [xchg](https://github.com/amichne/xchg).
