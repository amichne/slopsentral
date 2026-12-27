# Marketplace Catalog

Use this reference when editing `source/adaptable.marketplace.json`.

The catalog shape is governed by the source graph contract checked by
`tools/validate-source-graph.mjs`. Use harness projection only as proof
after source validation passes:

```sh
node tools/validate-source-graph.mjs
out="$(mktemp -d)"
python3 tools/project_marketplaces.py --source . --harness codex --out "$out/codex"
python3 tools/project_marketplaces.py --source . --harness github-copilot --out "$out/github-copilot"
python3 tools/project_marketplaces.py --source . --harness amp --out "$out/amp"
python3 tools/xchg_project.py --source . --harness claude --out "$out/claude"
python3 tools/project_marketplaces.py --source . --harness pi --out "$out/pi"
```

Each output path must not exist yet; set a new `out` for every run. Amp registers skills and turn-start instructions;
its other primitive kinds remain reference material. Projection is not host
activation or proof that a model selects a skill.

## Catalog Duties

The marketplace exposes the local source graph. It should list installable
plugin families and standalone primitives that should be discoverable.

## Plugin Entries

Each plugin entry should include:

- `type: "PLUGIN_ENTRY"`;
- a stable `name`;
- a local source path under `./plugins/<name>` relative to `source/`;
- the plugin version;
- a concise description;
- tags that describe capability, not provenance.

## Primitive Entries

Standalone skills, agents, hooks, and concepts should remain listed from their
canonical roots. Do not remove a primitive from the catalog merely because a
plugin also composes it.

## Review Checks

- Source paths exist.
- Plugin names match their manifest names.
- New skills are listed once under `skills`.
- New agents are listed once under `agents`.
- Tags are consistent with neighboring entries.
- The catalog validates with `node tools/validate-source-graph.mjs`.
