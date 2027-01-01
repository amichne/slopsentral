# Install for Pi

Consumers need macOS or Linux, Pi on `PATH`, Node.js 22.19 or later, curl, and system tar.
The Pi bootstrap needs no checkout, npm installation, system Python, uv, or Pkl.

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

## Turn hooks on or off

Slopsentral hooks start off in Pi. Skills, prompts, and the session rules work without them.
No current plugin has a hook that Pi can run, so `/hooks` shows none.
The generated-file guard and the skill route do not run in Pi.

When a later release adds one, enter `/hooks`, select it, and press Enter.
Your choice stays between sessions, in `slopsentral-hooks.json` in Pi's global instruction directory.
Invalid choices stop hook effects. The menu shows the path of the file to repair.
A context-hook failure blocks tool calls until a later request succeeds.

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

If you return to a release that expects the old hook settings format, move `slopsentral-hooks.json` aside before you restart Pi.

## Download failures

| Message or condition | What to do |
| --- | --- |
| GitHub rate limit | Set `GH_TOKEN` or `GITHUB_TOKEN`. It is sent only to `https://api.github.com` |
| Certificate error | Set `CURL_CA_BUNDLE` to your approved bundle |
| `fetch failed` | You have an old installer. Download the current one |
| `PI_COMPATIBILITY_UNVERIFIED` | This is a warning. Your Pi version was not tested. Restart Pi and check that the skills appear |
