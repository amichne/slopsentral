# Use one set of engineering practices in five coding agents

You teach Claude Code how you want a bug fixed: first a test that fails, then the fix.
A week later you open the same repository in Codex, and it has never seen that rule.
So you copy the file and adjust it to fit. Now you have two versions. Which one is right next month?

Slopsentral keeps one version. It holds engineering skills, agents, and hooks that are written once and packaged for the agent you use.
Five plugins group those capabilities for Claude Code, Codex, GitHub Copilot, Amp, and Pi.

[Install it](docs/cli-install.md) · [See what to ask](docs/index.md) · [See how one definition reaches five hosts](docs/how-it-works.md)

## What is this repository for?

It does two jobs:

- **It is the source of the plugins.** You can install them, read every instruction that they give your agent, and change them.
- **It is a working proof of [xchg](https://github.com/amichne/xchg).** xchg moves plugin marketplaces between hosts, and we depend on it to keep one definition for all five. Each skill, agent, and hook here is a real case that it must carry.

xchg builds the Claude Code and GitHub Copilot plugins that we publish.
Our older projector still builds the Codex, Amp, and Pi plugins while we move them to xchg.
CI builds those three with xchg too, and compares the results on every change.
[Where xchg fits](docs/how-it-works.md#where-does-xchg-fit) shows the current state for each host.

## What can I ask?

Ask in your own words. Your agent picks the skill.

| Ask | Skill | Plugin |
| --- | --- | --- |
| “This bug came back. Make the build reject it.” | `structural-prevention` | `software-engineering` |
| “Who reads this field? Check before I rename it.” | `parallel-tracks` | `software-engineering` |
| “Review this Kotlin change for states that should be impossible.” | `kotlin-review` | `kotlin-engineering` |
| “Why does our Gradle build keep missing the cache?” | `gradle-performance-engineering` | `kotlin-engineering` |
| “Test this inspection without starting a full IDE.” | `intellij-platform-testing` | `intellij-plugin-development` |
| “Write a schema for this config file and reject unknown fields.” | `manage-json-schemas` | `developer-tooling` |
| “Which facts in this runbook no longer match the code?” | `code-knowledge-base` | `repository-knowledge` |

[More questions](docs/index.md) lists the tasks by what you want to do.

## Follow one request

> The nightly export drops the last row. Fix it, and show me a test that failed before the fix.

1. Your agent sees the short description of each installed skill. The one for `tdd` covers proving a behavior change, so the agent opens it.
2. The skill asks for the cheapest check that can show the missing row. The agent writes it and runs it. It must fail because the row is missing. A broken fixture doesn't count.
3. The agent fixes the export and runs the same check again.
4. The agent reports each check as passed, failed, skipped, or not run.

Slopsentral supplied the procedure. Your agent chose it, wrote the code, and ran the check. You decide whether the test proves what you asked for.

Now ask the same thing in another host. It reads [the same `tdd` file](source/skills/tdd/SKILL.md), and you can [compare the published copies yourself](docs/how-it-works.md#is-it-really-the-same-skill).

## Which plugins do I need?

Start with `software-engineering` for code. Add a specialty when a task needs it.
For documentation alone, `repository-knowledge` is enough.

| Plugin | What it helps with |
| --- | --- |
| `software-engineering` | Design, tests, scripts, parallel agents, Git, pull requests, issues, and CI |
| `kotlin-engineering` | Kotlin design and review, application libraries, compiler proofs, and Gradle performance |
| `intellij-plugin-development` | IntelliJ plugin delivery, PSI, indexes, platform tests, and IDE diagnostics |
| `developer-tooling` | CLIs, schemas, OpenAPI, Pkl, language servers, structural search, and agent resources |
| `repository-knowledge` | Technical documents, glossaries, and facts pinned to the code that makes them true |

The [installation catalog](source/INSTALLATION.md) lists every skill, agent, and hook in each plugin.

## What can't it do?

- **It can't make an agent follow a skill.** The host decides what to load, and the model decides what to do with it.
- **It can't give every host every feature.** Amp gets the skills and instructions, for example, and no hooks. See [what each host supports](docs/how-it-works.md#host-support).
- **It grants no permission.** An installed plugin doesn't allow your agent to publish, deploy, or change your personal configuration.

## Set up

1. Install the `slopsentral` command on macOS or Linux:

   ```sh
   bash -o pipefail -c 'curl -fsSL https://github.com/amichne/slopsentral/releases/latest/download/install.sh | sh'
   ```

2. Install a plugin for your host. For Claude Code:

   ```sh
   slopsentral install --host claude --plugin software-engineering
   ```

3. Start a new session and ask a question that you can check:

   > Use the `tdd` skill. Pick one function in this repository and tell me the cheapest test that would catch a bug in it. Name the file and line. Don't edit anything.

The [install guide](docs/cli-install.md) has the other hosts, cloud environments, updates, and removal.

## Change Slopsentral

The [codebase map](docs/codebase.md) shows which file owns what. The [contributor guide](docs/developers/contribute.md) prepares a checkout and picks the checks for your change.
To install the command from a prepared checkout, run `python3 tools/toolchain.py run -- uv run --locked --script tools/slopsentral.py self install`.

These pages are also on the [public site](https://slopsentral.michne.com).
