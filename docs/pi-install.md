# Install for Pi

Consumers need macOS or Linux, Pi on `PATH`, Node.js 22.19 or later, curl, and system tar.
The hooks need [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.12.9 or later on `PATH`, and Python 3.12 or 3.13.
If uv finds no such Python, run `uv python install 3.13`.
The Pi bootstrap needs no checkout, npm installation, or Pkl.

If you have the [`slopsentral` command](cli-install.md), run `slopsentral install --host pi`.
Without it, run this from your project directory:

```sh
bash -o pipefail -c 'curl -fsSL https://github.com/amichne/slopsentral/releases/latest/download/install-pi.sh | sh'
```

Restart Pi after installation. Both methods install all five plugins.
Use one method only. Do not also add a plugin directory by hand, because that registers it twice.

## Use the skills

Name a skill with `/skill:`, such as `/skill:kotlin-review`.
The `/slopsentral-*` prompts give the current session a role. They start no separate agent.

```text
/slopsentral-impact-scout At HEAD, trace slice-owner from its source to Pi registration. Cite paths. Do not edit or run checks.
```

## Parallel work

Pi needs [pi-subagents](https://pi.dev/packages/pi-subagents) to run child sessions:

```sh
pi install npm:pi-subagents@0.91.0
```

Restart Pi, then ask for `/skill:parallel-tracks`.
The aggregate and the standalone Software Engineering package register the same child profiles.

Watch for these conditions:

- **Your own profile wins.** A user or project profile with the same name replaces ours. Look at the active one with `subagent({ action: "get", agent: "impact-scout" })`.
- **Writers share one checkout by default.** Set `worktree: true` for each writer that runs at the same time, and start from a clean checkout.
- **`ok: true` is not acceptance.** Read each step's `acceptance` in the run directory's `status.json`. `review-required` means that the patch still needs an independent review.
- **No Pi session has shown how Pi judges a `delivery-steward` result.** Check the pull request yourself.

## Hooks

Three hooks run from the first session, and you turn nothing on:

- **Session rules.** They add the conduct and type-design rules to each session.
- **Generated-file guard.** It refuses an edit to a file that Git marks as `linguist-generated`.
- **Skill route.** It stops a matching edit or command once and names the skill to read. The agent repeats the call.

**Keep uv on `PATH`.** Without it, Pi refuses each edit and each shell command, and the session rules are absent.
Pi shows the cause, such as `uv: not found`. You can still read files.

Each time that you resume a session, it gets the session rules again. Start a new session, or use `/compact`, when a session has many copies.

Child sessions of the agents in this package run the guard and the skill route. They do not get the session rules.
A child session of an agent from another package can run without them, such as the built-in `worker` of `pi-subagents`.

There is no command that turns off one hook. The `/hooks` command of earlier releases is gone.
To run without the hooks, start Pi with `--no-extensions`, which also turns off your other extensions.

## Scope, updates, and recovery

Add these options after `sh` in the bootstrap command, for example `| sh -s -- --project`:

| Option | Result |
| --- | --- |
| None | Installs for you, in `~/.pi/agent` or `PI_CODING_AGENT_DIR` |
| `-s -- --project` | Installs for the current project |
| `-s -- --version X.Y.Z` | Installs a named release |
| `-s -- --rollback` | Restores the settings from before the installation |
| `-s -- --project --rollback` | Restores the settings of the project |

Run the same command again to update. `CURRENT` means that there is nothing to do.

Setup replaces older Slopsentral registrations.
It preserves unrelated settings and saves private preimages.
It does not overwrite your later edits. It stops with `CONFIG_CHANGED`.
A link whose name contains `slopsentral` in an extensions directory also stops it. Remove that link, then run setup again.

Earlier releases kept a Python in `~/.pi/slopsentral-hook-runtime` and hook choices in `slopsentral-hooks.json`.
This release reads neither. You can delete both if you do not go back to such a release.
If you go back to a release that expects the old hook settings format, move `slopsentral-hooks.json` aside before you restart Pi.

## Setup failures

| Message or condition | What to do |
| --- | --- |
| `UV_UNAVAILABLE` | Install uv 0.12.9 or later, and put it on `PATH` |
| `UV_UNSUPPORTED` | Update uv |
| `HOOK_PYTHON_UNAVAILABLE` | Run `uv python install 3.13` |
| GitHub rate limit | Set `GH_TOKEN` or `GITHUB_TOKEN`. It is sent only to `https://api.github.com` |
| Certificate error | Set `CURL_CA_BUNDLE` to your approved bundle |
| `fetch failed` | You have an old installer. Download the current one |
| `PI_COMPATIBILITY_UNVERIFIED` | This is a warning. Your Pi version was not tested. Restart Pi and check that the skills appear |
