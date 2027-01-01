# Plugins and profiles

Use plugin manifests to select capabilities without another copy of their implementation.
Use profiles for repeatable Codex selections.

## Marketplace and plugins

[source/adaptable.marketplace.json](../../source/adaptable.marketplace.json) owns the provider-neutral marketplace and primitive references.
Each `source/plugins/<name>/plugin.json` selects those references for one installable plugin.
References name a type, canonical path, source, and identity.

For example, [Software Engineering](../../source/plugins/software-engineering/plugin.json) selects `skills/semantic-ratchet` and the `generated-edit-guard` hook.
The resolver carries each reference's dependencies into the package.
The plugin folder does not own copies of their payloads.

The [installation catalog](../../source/INSTALLATION.md) lists current selections.
Regenerate it after composition changes:

```sh
node tools/catalog.mjs --write
```

A change of the plugin list or of a plugin description also changes the [Claude marketplace on `main`](../projection.md#compatibility-and-supported-scope).

## Profiles

`source/profiles/` declares marketplace sources, selected plugins, hook policy, and reconciliation behavior.
The [Kotlin repository profile](../../source/profiles/kotlin-repo-default.json) selects Software Engineering and Kotlin Engineering.
It does not select Repository Knowledge.

A profile describes an explicit configuration operation.
Its selection does not tell an agent to run every skill.
The [profile lifecycle](../profile-lifecycle.md) owns planning, application, receipts, and recovery.
Amp does not support workflow profiles.

## Admission and projection

The [graph validator](../../tools/validate-source-graph.mjs) rejects missing paths, conflicting identities, cycles, and duplicate hook selection.
[The IR emitter](../../tools/xchg_ir.py) translates admitted source for xchg, which publishes every
harness.
Projection captures bytes and modes, then records digests in a lock.
The projector rejects an existing destination.

After a composition edit, run:

```sh
node tools/validate-source-graph.mjs
out="$(mktemp -d)"
python3 tools/xchg_project.py --source . --harness codex --out "$out/codex"
python3 tools/xchg_project.py --source . --harness github-copilot --out "$out/github-copilot"
python3 tools/xchg_project.py --source . --harness amp --out "$out/amp"
python3 tools/xchg_project.py --source . --harness claude --out "$out/claude"
python3 tools/xchg_project.py --source . --harness pi --out "$out/pi"
git diff --check
```

Run them through `python3 tools/toolchain.py run --`, which supplies the pinned tools.
Set a new `out` for every run.
The [projection runbook](../projection.md) includes runtime setup and Pi packaging.
These gates establish composition and package content.
Native discovery and model behavior need separate host evidence.
