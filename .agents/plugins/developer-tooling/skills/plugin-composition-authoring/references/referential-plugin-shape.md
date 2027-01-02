# Referential Plugin Shape

Use this reference for `source/plugins/<name>/plugin.json` in this repository.

The manifest shape is governed by the source graph contract checked by
`tools/validate-source-graph.mjs`. Validate plugin references with the
repository gate and the focused composition helper:

```sh
node tools/validate-source-graph.mjs
uv run --locked --script source/skills/plugin-composition-authoring/scripts/check_plugin_composition --plugin <name>
```

## Manifest Pattern

```json
{
  "type": "PLUGIN",
  "schemaVersion": 1,
  "name": "example-family",
  "version": "0.1.0",
  "description": "Capability family composed from independent primitives.",
  "homepage": "https://example.com/example-family",
  "presentation": {"displayName": "Example Family", "category": "Productivity"},
  "skills": [],
  "agents": [],
  "instructions": [],
  "hooks": [],
  "resources": [],
  "metadata": {
    "composition": "referential"
  }
}
```

## Primitive References

Each referenced primitive should point to the `source/` graph root as its
source and then to the primitive path:

```json
{
  "type": "SKILL",
  "source": {
    "type": "LOCAL_SOURCE",
    "path": "./"
  },
  "path": "skills/example-skill",
  "name": "example-skill"
}
```

Use the same shape for `AGENT`, `INSTRUCTION`, and `HOOK` references with the
appropriate path and name. An entry in `skills` can also have a `presentation`
with `displayName`, `shortDescription`, or `defaultPrompt`, for a host that lists them.

`RESOURCE` uses that reference shape for one regular executable or data file
under a skill's `scripts/` or `assets/`, or under `source/schemas/`. It excludes
`SKILL.md`, directories, symlinks, and destination aliases. Declare its canonical
identity in the marketplace. A plugin may select it through `resources`, and
a hook may require it through `dependsOn`. Resource dependencies may contain
only resources. Use a full skill reference when its procedure is required.
The contract is in `source/schemas/primitives/resource-reference.schema.json`;
see `guidance/workflow-resources.md` for the Pkl example and validation evidence.

For Codex session-wide concepts, reference a `HOOK` from the plugin and keep
the plugin's `instructions` array empty. The hook metadata owns an
`INSTRUCTION` dependency on `concepts/<name>/core.md`; projection can then copy
the concept into the installed plugin while the hook injects it at
`SessionStart`.

## Rules

- Do not place copied skill or agent directories inside the plugin.
- Several plugins may reference the same agent, instruction, or resource. Reference
  each skill from one plugin; only a hook's own `dependsOn` can carry it into another.
- Keep each primitive listed once in the marketplace with one source path.
- Profiles may share skills, agents, and instruction chunks. Select each hook
  through one plugin closure; provider packaging does not prove one execution.
- Do not reference runtime caches or installed marketplace bundles.
- Do not add unsupported schema fields to satisfy a UI wish.
- Do not make installed skills resolve `concepts/*` or `skills/*` as
  repository-relative paths; those roots are source-graph addresses, not skill
  resource paths.
- If a plugin needs non-primitive resources, keep them plugin-adjacent and do
  not confuse them with primitive ownership.
