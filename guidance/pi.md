# Pi packages and setup

Read this page before you change the Pi bootstrap, packages, native hooks, or recovery.
[Install for Pi](../docs/pi-install.md) tells users how to install.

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

## Change contract

Setup admits the release tag, asset digests, source identity, and successful main validation before configuration writes.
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
xchg writes the version of the plugins into `package.json`. With `--version`, the packager rejects a tree of another version with `VERSION_DIFFERS`.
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
