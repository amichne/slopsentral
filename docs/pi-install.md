# Install Slopsentral for Pi

Use the Pi bootstrap for native aggregate installation, project scope, and rollback.
For personal installation through the shared command, use the [command guide](cli-install.md).
Both paths use the same native setup owner.

Consumers need macOS or Linux, Pi on `PATH`, Node.js 22.19 or later, curl, and system tar.
The Pi bootstrap needs no checkout, npm installation, system Python, uv, or Pkl.
Setup downloads its private hook runtime before activating configuration.

```sh
bash -o pipefail -c 'curl -fsSL https://github.com/amichne/slopsentral/releases/latest/download/install-pi.sh | sh'
```

Run it from the project whose old Slopsentral registration needs migration.
The source entry point remains `tools/install-pi.sh`.
Setup admits the release tag, asset digests, source identity, and successful main validation before configuration writes.

## Download failures

The launcher and installer use curl for HTTPS downloads.
They use curl certificate trust and proxy settings.
Use `CURL_CA_BUNDLE` for an approved certificate bundle.
TLS checks remain enabled. Redirects must use HTTPS.

For a GitHub API rate-limit error, supply `GH_TOKEN` or `GITHUB_TOKEN` in the setup shell.
The installer sends it only to `https://api.github.com` through curl input.
Release downloads receive no authorization header.

Older installers used Node `fetch` after curl.
A `fetch failed` error can reflect different certificate trust or proxy routes.
The current installer reports the host and curl exit code or HTTP status.
An error string alone does not establish its network cause.

## Checkout dependency failures

Consumer setup does not need checkout dependencies.
For maintainer projection, `ERR_MODULE_NOT_FOUND` for `ajv` means the checkout lacks its schema dependencies.
Install locked production dependencies for projection alone:

```sh
npm ci --omit=dev --ignore-scripts
```

The full maintainer suite needs `npm ci --ignore-scripts`.
An npm `E403` means the registry denied the request.
Use the registry administrator's access process when that dependency set is necessary.
A fresh checkout or a peer-dependency notice does not explain the denial.

## Installed Pi compatibility

Setup needs `pi --version` to succeed within 10 seconds.
It accepts local version strings.
`PI_COMPATIBILITY_UNVERIFIED` reports a best-effort warning rather than a version rejection.
Executability alone cannot establish native discovery or event support.
Restart Pi after installation.

The aggregate exposes the five catalog plugins through native resources.
A skill that several plugins carry registers once. Each plugin also has a native local-package manifest.
Install the aggregate or selected plugin directories, without duplicate registration.
Use native commands such as `/skill:semantic-ratchet` or `/skill:kotlin-review`.
The `/slopsentral-*` role prompts use the current session and model.
They do not start separate agents.

## Parallel work

Use `/skill:parallel-tracks` to plan ownership and combine results.
For child sessions, install [pi-subagents](https://pi.dev/packages/pi-subagents) separately if you want it.

```sh
pi install npm:pi-subagents@0.79.0
```

Restart Pi. Inspect each role with the `subagent` tool's `get` action in the same directory and scope you will use for dispatch.
For example, use `subagent({ action: "get", agent: "impact-scout" })`.
The aggregate and the standalone Software Engineering package register the same child profiles.
Compare the resolved path, instructions and tools with the current Software Engineering package's `subagents/<role>.md`.
The readers `impact-scout` and `proof-reviewer` use `read, grep, find, ls`. `slice-owner` and `delivery-steward` add `edit, write, bash`.
The extension can also give each child `contact_supervisor` to reach the parent.
All four disable nested delegation. User and project definitions can override package names.
If a profile differs or you cannot verify it, send the current role instructions and assignment to a compatible generic child or work locally.

For concurrent writers, use a clean Git checkout at the agreed base and set `worktree: true` on each `runs.all` item.
Distinct keys identify results but leave the checkout shared by default.
Collect each child's `artifactPaths`. Look for `handoff.json` there or inside the returned run directory.
Check the base commit, changed files and referenced patch before applying it.
If the checkout is dirty or managed worktrees are unavailable, run one writer at a time.

Check each step's `acceptance` in the run directory's `status.json`.
A writer can finish with `ok: true` while Pi rejects its evidence.
Have the writer return the requested `acceptance-report` and resolve any rejection.
If the status is `review-required`, complete the specified independent review before accepting the patch.
A `delivery-steward` also has the `writer` acceptance role, but it returns no patch. No Pi session has shown how Pi judges that result.

For a local pass, append the assignment to `/slopsentral-impact-scout`, `/slopsentral-slice-owner`, `/slopsentral-proof-reviewer` or `/slopsentral-delivery-steward`.
These prompts inherit the current session's tools. For example, try a read-only investigation.

```text
/slopsentral-impact-scout At HEAD, trace slice-owner from its source to Pi registration. Cite paths. Do not edit or run checks.
```

## Turn hooks on or off

Slopsentral hooks start off in Pi, including after an upgrade from the old settings format.
Pi still loads native project instructions and the package's shared instructions, skills, and role prompts.

1. Enter `/hooks` in interactive Pi.
2. Select a hook. Press Enter or Space to switch it between `on` and `off`.
3. Press Esc to return.

Each row lists the events and commands for that hook. Turn on only the hooks you want.
Pi runs only `SessionStart`, `UserPromptSubmit`, and `Stop` hooks, and loads agent conduct in process.
No current plugin has another hook for Pi, so `/hooks` reports that no Slopsentral hooks are loaded.
The generated edit guard and the [skill route](developers/hooks.md#skill-route) run before a tool call, so neither works in Pi.

Choices apply at the next request or turn end. An admitted turn keeps its current result.
Choices persist across Pi sessions in `slopsentral-hooks.json` in Pi's global instruction directory.
The old format stored opt-outs only. Use `/hooks` to turn on a hook after an upgrade.
The menu saves the new format on the first change.
Invalid choices stop hook effects. The menu reports the file path for repair.

## Hook runtime

The bootstrap provisions CPython 3.12.14 under `~/.pi/slopsentral-hook-runtime`.
Personal and project packages share that private runtime; project files cannot select its executable.
It verifies a pinned uv 0.12.9 archive, uses that setup tool to install Python, and removes the tool afterward.
Setup needs network access for these downloads. It keeps TLS verification enabled.
The runtime targets macOS and Linux with glibc on arm64 and x64.

Managed hooks invoke the private interpreter directly, with isolated imports and bytecode writes disabled.
Hook execution needs neither network access nor system Python or uv.
Emitted status and review commands keep the private interpreter and instruction scope, including when status returns the next review command.
The runtime receipt binds the platform, relative executable path, and interpreter digest.
Repeat setup verifies the interpreter before reporting it ready.
Setup writes no host settings when runtime preparation fails.

Direct native package installation bypasses the bootstrap and retains the external uv requirement.
The private runtime supports the current hooks, whose declared dependency lists are empty.
A future hook with third-party dependencies requires an explicit runtime update and otherwise reports `HOOK_RUNTIME_UNSUPPORTED_DEPENDENCIES`.
Missing or changed runtime files produce explicit failures.
A context-hook failure blocks tool calls until a later request succeeds.
Processes obey time limits, output limits, and cancellation.

## Scope, updates, and recovery

Personal scope uses `~/.pi/agent` or `PI_CODING_AGENT_DIR`.
For project scope, append `-s -- --project` after `sh` in the bootstrap command.
For a named release, append `-s -- --version X.Y.Z`.
Run the same command for updates. An identical version returns `CURRENT`.

Setup migrates recognized personal and current-project registrations.
It preserves unrelated settings and saves private preimages.
Ambiguous legacy extensions and edited installed bytes stop setup.
A symbolic link in an extensions directory, such as one from a dotfiles checkout, stays in place.
Setup neither follows nor removes it. A link whose name contains `slopsentral` still stops setup.

Use `--rollback` from the same project and scope to restore recorded preimages.
Project recovery needs both `--project --rollback`.
Rollback still admits the release, but needs neither Pi nor tar.
It never runs project-cached recovery code.
If you return to a release that expects the old hook settings format, move the new settings file aside before you restart Pi.
Later edits return `CONFIG_CHANGED` and remain intact.

## Maintainers

[The IR emitter](../tools/xchg_ir.py) and xchg own package shapes.
[Native setup](../tools/setup-pi.mts) owns migration, removal, and recovery.
The [adapter](../source/hooks/pi/adapter.ts) owns event translation.
Use a fresh external output:

```sh
python3 tools/xchg_project.py --source . --harness pi --out /tmp/slopsentral-pi-fresh
npm run check:javascript
node --test tools/tests/pi-*.test.mjs
```

The maintainer dependency pins Pi 1.3.0 for executable evidence.
[Archive installation](../tools/tests/pi-install.test.mjs), [setup](../tools/tests/pi-setup.test.mjs), and
[hook tests](../tools/tests/pi-hooks.test.mjs) exercise those mechanisms without model requests.
They do not establish compatibility with every Pi version.

The [release workflow](releases.md) promotes tested bytes without a rebuild.
A checkout edit reaches consumers only through a new qualified release.
Older immutable releases keep their historical requirements.

## Maintainer change contract

Read this section when changing the implementation or packaging of this owner.
Consumer installation alone does not require a source rewrite.

`tools/install-pi.sh` preserves the documented curl-to-shell entry point.
It delegates to the tested native installer from the selected stable release.
`tools/setup-pi.mts` owns settings migration, removal, and private recovery.
xchg projects native packages for all catalog plugins from the document of `tools/xchg_ir.py`.
`source/hooks/pi/adapter.ts` maps canonical hooks to native Pi events.
Skills and role prompts use native discovery. A skill that several plugins carry registers once.
`tools/package_pi.py` accepts only a Pi tree with the lock that xchg wrote.
The archive holds the files of that tree, including `xchg-lock.json`, and no other file.
Every file in a plugin directory must have the digest and the executable bit that
`xchg-lock.json` records, and a missing or additional file is rejected.
The lock does not record the root `package.json` and `marketplace.json`.
The catalog must list the plugins of the lock, and each resource that `package.json` selects must exist.
The packager accepts a `package.json` that no longer selects a resource.
It also rejects another package or catalog name, scripts, and dependencies.
Some other changes pass, such as a new description.
`--version` writes the release version into the root `package.json`.
Setup reads `xchg-lock.json` from the archive and rejects another lock type, schema version, or host.
The package root must hold `package.json`, `marketplace.json`, `xchg-lock.json`, and one directory for
each plugin of the lock, and no other entry.
Setup rejects a plugin file that is changed, missing, or additional, or whose executable bit differs from the lock.
The release receipt binds the two root files without a digest in the lock, because it holds the digest of the whole archive.
`tools/package_pi.py`, `tools/pi_candidate.py`, and `tools/setup_assets.py` own
archive validation and source-bound candidate/installer receipts.
`Release Slopsentral` publishes retained tested bytes only after a successful main
version increment. It is independent of `Publish Harnesses`; do not restore retired Pi extensions,
workflow emulation, or the old documentation/projector stack.
`tools/install-pi.sh` must not add Python, uv, Pkl, or npm prerequisites.
Run `npm run check:javascript`, `node --test tools/tests/pi-*.test.mjs`, and the focused
Python Pi checks after installer/release changes. The Pi tests project the
current source, or use the package that `SLOPSENTRAL_PI_PACKAGE` names.
Use `SLOPSENTRAL_PI_ARCHIVE` to exercise archive installation.
Run `node --test tools/tests/pi-bootstrap.test.mjs` after launcher changes.
