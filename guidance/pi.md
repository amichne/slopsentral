# Pi packages and setup

Read this page before you change the Pi bootstrap, packages, native hooks, or recovery.
[Install for Pi](../docs/pi-install.md) tells users how to install.

[The IR emitter](../tools/xchg_ir.py) and xchg own package shapes.
[Native setup](../tools/setup-pi.mts) owns migration, removal, and recovery.
xchg owns the extension that runs the hooks and translates the events.
Use a fresh external output:

```sh
python3 tools/xchg_project.py --source . --harness pi --out /tmp/slopsentral-pi-fresh
npm run check:javascript
node --test tools/tests/pi-*.test.mjs
```

The maintainer dependency pins Pi 1.3.0 for executable evidence.
[Archive installation](../tools/tests/pi-install.test.mjs), [setup](../tools/tests/pi-setup.test.mjs), and
[host tests](../tools/tests/pi-host.test.mjs) exercise those mechanisms without a request to a real model.
They do not establish compatibility with every Pi version.

The [release workflow](releases.md) promotes tested bytes without a rebuild.
A checkout edit reaches consumers only through a new qualified release.
Older immutable releases keep their historical requirements.

## Change contract

Setup admits the release tag, asset digests, source identity, and successful main validation before configuration writes.
`tools/install-pi.sh` preserves the documented curl-to-shell entry point.
It delegates to the tested native installer from the selected stable release.
`tools/setup-pi.mts` owns settings migration, removal, and private recovery.
xchg projects native packages for all catalog plugins from the document of `tools/xchg_ir.py`.
Each plugin with hooks gets `xchg/extension.mjs` and `xchg/plugin.json` from xchg.
The first is the extension that Pi loads, and the second holds the authored bindings. Do not edit them here.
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
xchg writes the version of the plugins into `package.json`. With `--version`, the packager rejects a tree of another version with `VERSION_DIFFERS`.
Setup reads `xchg-lock.json` from the archive. It rejects an archive without that file with `LOCK_ABSENT`, and a lock of
another type, schema version, or host with `LOCK_IDENTITY_DIFFERS`.
The package root must hold `package.json`, `marketplace.json`, `xchg-lock.json`, and one directory for
each plugin of the lock, and no other entry.
Setup rejects a plugin file that is changed, missing, or additional, or whose executable bit differs from the lock.
The release receipt binds the two root files without a digest in the lock, because it holds the digest of the whole archive.
`tools/package_pi.py`, `tools/pi_candidate.py`, and `tools/setup_assets.py` own
archive validation and source-bound candidate/installer receipts.
`Release Slopsentral` publishes retained tested bytes only after a successful main
version increment. It is independent of `Publish Harnesses`; do not restore retired Pi extensions,
workflow emulation, or the old documentation/projector stack.
`tools/install-pi.sh` must not add Pkl or npm prerequisites.
Run `npm run check:javascript`, `node --test tools/tests/pi-*.test.mjs`, and the focused
Python Pi checks after installer/release changes. The Pi tests project the
current source, or use the package that `SLOPSENTRAL_PI_PACKAGE` names.
Use `SLOPSENTRAL_PI_ARCHIVE` to exercise archive installation.
Run `node --test tools/tests/pi-bootstrap.test.mjs` after launcher changes.

## Hook runtime

The extension of xchg starts each hook with the command of its binding, as Claude Code does.
The hooks therefore need uv 0.11.32 or later on `PATH`, and Python 3.12 or 3.13 that uv can find. Setup asks for uv 0.12.9.

Pi refuses a tool call when a hook before that call cannot start, ends with an error, or runs out of time.
Without uv, Pi thus refuses each edit and each shell command, and the session has no agent conduct.
It can still read files. When only the context hook fails, Pi shows the reason and the session goes on without the policy.
[The host tests](../tools/tests/pi-host.test.mjs) show both cases with the real Pi command.

`setup-pi.mts` therefore examines uv and Python before its first request and its first write:

| Code | Cause |
| --- | --- |
| `UV_UNAVAILABLE` | No uv is on `PATH`. |
| `UV_UNSUPPORTED` | uv is older than 0.12.9. |
| `HOOK_PYTHON_UNAVAILABLE` | uv starts no script with the needs of the hooks. The message ends with the cause. |

The bootstrap script has downloaded that file by then, but it has changed no Pi configuration.
The hooks and this script start with `--no-config`, so uv looks for no `uv.toml`. Its environment variables still count, such as `UV_PYTHON` and `UV_CONFIG_FILE`.
Setup does not let uv download Python, because a download in a hook can use the time limit of that hook.
An installation with `pi install` skips these checks, and the hooks have the same needs there.

The policy is a message of the session. The hook runs again at each resume, fork and compaction, and the extension adds the policy only when the session does not hold it or when its text has changed.
When Pi compacts between two requests of one run, the next request can come before the new copy. This is from the source of Pi 1.3.0, and no run covers it.

Releases with the earlier adapter put a private Python in `~/.pi/slopsentral-hook-runtime`.
Setup neither reads nor removes it, because a return to such a release needs it.

The child profiles that this package registers for `pi-subagents` load the extension too.
In such a child, only the hooks before a tool run, so it gets no agent conduct.
A child of an agent from another package, such as the built-in `worker`, can run without these hooks.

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
