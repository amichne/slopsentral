# Install

One command installs the plugins on each host that you use.
It supports Claude Code, Codex, GitHub Copilot, Amp, and Pi on macOS and Linux.

## Before you start

- Install your coding host first. Its command must be on `PATH`.
- You need nothing else for most hosts. The installer gets uv and Python when they are absent.
- If uv is installed, it must be version 0.12.9 or later. Update an older one yourself.
- Pi also needs Node.js 22.19 or later, curl, tar, and uv 0.12.9 or later on `PATH`.

## Install the plugins

1. Install the `slopsentral` command:

   ```sh
   bash -o pipefail -c 'curl -fsSL https://github.com/amichne/slopsentral/releases/latest/download/install.sh | sh'
   export PATH="$HOME/.local/bin:$PATH"
   ```

   Add the `export` line to your shell profile too. Without it, a host that you start in a new terminal may not find uv.

2. Install plugins for your host. Start with Software Engineering:

   ```sh
   slopsentral install --host claude --plugin software-engineering
   slopsentral install --host codex --plugin software-engineering --plugin kotlin-engineering
   slopsentral install --host copilot --all
   slopsentral install --host amp --plugin developer-tooling
   slopsentral install --host pi
   ```

   Pi always installs the complete set.

3. Start a new session in the host.
4. In Codex, [trust the hooks](#trust-the-hooks-in-codex).

To choose from a menu, install [Gum](https://github.com/charmbracelet/gum#installation) and run `slopsentral setup`.

### Use Claude on the web or Claude Desktop

1. Open [Customize](https://claude.ai/customize) and select the **Plugins** tab.
2. Select **Add**, then **Add marketplace**.
3. Select **Add from a repository** and enter `amichne/slopsentral`.
4. Add the plugins that you need.

These plugins also sync to Claude Code. Do not install them there a second time, because you then get two copies.

### Use the native Claude Code commands

```sh
claude plugin marketplace add 'https://github.com/amichne/slopsentral.git#harness/claude'
claude plugin install software-engineering@slopsentral
```

Keep the `#harness/claude` part. Without it, the `slopsentral` command cannot manage the installation later.

## Check the installation

Ask the agent in a new session:

> List the Slopsentral skills that you can use, and the session rules that you received.

If the skills are absent, start a new session, then look at the plugin list of the host.
If the skills are present in Codex but the session rules are absent, trust the hooks.

## Trust the hooks in Codex

Codex does not run a plugin hook until you trust it, **and it asks again after each plugin update**.
Until then it skips the hooks. `codex exec` gives no warning.

- In the CLI, open `/hooks`.
- In the desktop app, open **Settings > Hooks**.

## Update or remove

```sh
slopsentral update --host codex --plugin software-engineering
slopsentral remove --host codex --plugin software-engineering
slopsentral self update
slopsentral self remove
```

Use `--all` to update every installed plugin.
`self remove` removes the command and keeps the plugins in your hosts.
The command does not overwrite files that you edited. It stops and names the conflict.

## Watch for these conditions

| Condition | Result | What to do |
| --- | --- | --- |
| uv is missing or too old on a Copilot or Pi machine | Copilot and Pi refuse edits and shell commands | Install uv 0.12.9 or later, and keep it on `PATH` |
| uv is too old on a Codex machine | Codex refuses file edits and shell commands | Update uv |
| A Codex plugin was updated | The hooks do not run | Trust the hooks again |
| The marketplace is registered two times | Duplicate skills and hooks | Keep one registration |
| A plugin has a retired name | It gets no more updates | Remove it, then install its [replacement](#replace-a-retired-plugin) |
| GitHub reports a rate limit | The installation stops | Sign in with `gh auth login`, or set `GH_TOKEN` |
| A company certificate is necessary | The download fails | Set `CURL_CA_BUNDLE` to the approved bundle |

### Replace a retired plugin

| Retired plugin | Install this |
| --- | --- |
| `engineering-excellence` | `software-engineering` |
| `api-contracts`, `personal-configuration`, `pkl-workflows` | `developer-tooling` |
| `pkl-repository-checks`, `repository-source-checks`, `skill-read-policy` | None. Run those checks as commands in your repository |

## Install in a cloud environment

Claude Code on the web and Codex cloud run a setup script before the agent starts.
Add these lines to that script:

```sh
f=$(mktemp)
if curl -fsSL https://raw.githubusercontent.com/amichne/slopsentral/main/cloud-setup.sh -o "$f"; then
  SLOPSENTRAL_HOSTS=claude SLOPSENTRAL_PLUGINS="kotlin-engineering software-engineering" bash "$f"
else
  echo "slopsentral cloud setup: could not download cloud-setup.sh" >&2
fi
```

| Variable | Default | Values |
| --- | --- | --- |
| `SLOPSENTRAL_HOSTS` | `auto` | `auto`, or `claude` and `codex` separated by spaces or commas |
| `SLOPSENTRAL_PLUGINS` | `all` | `all`, or plugin names separated by spaces or commas |
| `SLOPSENTRAL_CLOUD_STRICT` | `0` | `1` stops the session from starting when a step fails |

- Put the variables on the command line, as shown. Claude Code sets its own environment variables after this script runs.
- For Codex, set `SLOPSENTRAL_HOSTS=codex`.
- A failed step prints a line that starts with `✗`, and the session still starts. Read the setup log when a plugin is absent.
- In Codex cloud, ask the agent to list its skills. OpenAI does not document plugins for cloud tasks.

## More detail

- [Command reference](cli-reference.md): every option, versions, and automation.
- [Pi](pi-install.md): project scope, hooks, child sessions, and rollback.
