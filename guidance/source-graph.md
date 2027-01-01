# Source graph

Read this before changing anything under `source/skills`, `source/agents`,
`source/hooks`, `source/plugins`, `source/profiles`, `source/instructions`,
`source/schemas`, `source/adaptable.marketplace.json`, or the generated catalogs.
[Architecture](../source/ARCHITECTURE.md) explains the owners and evidence limits.
Portable concepts follow [their own instructions](../source/concepts/AGENTS.md).

## Primitives

- Each skill, agent, hook, instruction, concept, profile, eval, and schema is an
  atomic primitive with one responsibility, owned under its kind's root in
  `source/`. It stays useful without any plugin.
- `source/adaptable.marketplace.json` owns the single identity of each
  distributed primitive: plugins, skills, agents, instructions, hooks, and
  resources. Profiles, concepts, evals, and schemas are identified by their path
  under their own root. Keep identities unique; reject conflicting paths and cycles.
- Reference related primitives by stable path or name; do not copy their content.
- Enforce JSON and executable contracts with manifests, schemas, scripts, or
  tests rather than prose agreements.
- For an existing procedure, inspect its canonical owner and current consumers,
  then refine it. Create a primitive only when the graph has no suitable owner.
- Keep upstream and system skills outside local ownership. Preserve provenance,
  or make a local rewrite with a distinct name. Keep public-safe provenance for
  imported agents and hooks.

## Skills

- `source/skills/<name>/SKILL.md` has YAML frontmatter with `name` and
  `description`. The folder name, `name`, marketplace name, and plugin reference
  match; use lower-case hyphenated names.
- Open and close the frontmatter with a line that is exactly `---`, and end each
  line with a line feed. The validator rejects any other fence as `UNREADABLE`,
  because hosts disagree about where such frontmatter ends.
- `description` is the trigger: what the skill does and when to use it. The
  catalogs derive from it, so run `node tools/catalog.mjs --write` after a
  trigger or composition change. After a change of the plugin list, of a
  plugin description, or of the marketplace name, owner, or description, also run
  `python3 tools/toolchain.py run -- uv run --locked tools/generated.py --write claude-marketplace`.
- `source/skills/<name>/skill.json` declares the skill's facts under
  [their schema](../source/schemas/primitives/skill-facts.schema.json). Every
  skill needs one, because an absent file fails validation. Start from the
  [template](../source/templates/primitives/skill/skill.json.tmpl).
- `invocation` is `IMPLICIT`, or `EXPLICIT_ONLY` when only the user may select the
  skill. The validator rejects a host file that disagrees. `EXPLICIT_ONLY` requires
  `disable-model-invocation: true` in `SKILL.md` and
  `policy.allow_implicit_invocation: false` in `agents/openai.yaml`; `IMPLICIT`
  forbids both. Write the host files by hand.
- Start `description` with `Explicit-only:` for an `EXPLICIT_ONLY` skill and for no
  other skill. The validator rejects a description that disagrees with `invocation`.
- The only frontmatter keys are `name`, `description`, and
  `disable-model-invocation`. Write each at most once, as a plain `key: value`
  line. The validator rejects every other line, such as a quoted key, a comment, or
  `user-invocable`, because a host could read a policy from it that `skill.json`
  does not declare.
- Write each `name` and `description` so that a YAML parser reads the same text.
  Use double quotes when the value holds a colon and a space, or a space and `#`,
  and when it does not start with a letter. Inside them, escape only `"` and `\`,
  each with a backslash. The validator rejects an unquoted
  `description: Explicit-only: use it`, because a YAML parser finds a second key
  there. [One reader](../tools/frontmatter.mjs) serves the validator and the
  catalogs, and [a conformance test](../tools/python_checks/test_frontmatter_conformance.py)
  compares it with a YAML parser.
- `governs` lists the actions that mark the skill's situation. Each entry has an
  `action` (`EDIT` or `COMMAND`), a `pattern`, and an `example`. The discovery
  evals and [the IR emitter](../tools/xchg_ir.py) read these entries.
- The validator rejects a `pattern` outside the portable subset of xchg, such as
  one with a lookahead, a backreference, or a repeated group. The message shows
  where the pattern leaves the subset. xchg applies the same rule when it projects
  the skill. The validator reads xchg's expressions and limits from
  [the generated grammar](../tools/governs-grammar.json), and
  [a conformance test](../tools/python_checks/test_governs_conformance.py) requires
  one verdict from both on xchg's own patterns. After a change of the pinned xchg
  commit, run `python3 tools/toolchain.py run -- uv run --locked tools/generated.py --write claude-marketplace governs-grammar governs-matcher`.
- [One search](../tools/governs-match.mjs) decides whether a pattern finds a text,
  for the validator and for the discovery grader. It gives the answers of xchg's own
  search and never backtracks. Its steps are at most the length of the pattern
  times the length of the text, each plus one.
- A hook script searches with xchg's own code. [A generator](../tools/governs_matcher.py)
  copies it from the pin to `source/hooks/xchg_*.py`.
- An `example` is one line of printable ASCII with at most 256 characters. The
  validator rejects an example that its pattern misses or that another entry of
  the skill repeats.
- Keep `SKILL.md` to the trigger, workflow, completion criteria, and reference
  router. State each reference's condition before its link.
- Put details in one-level `references/`, repeated deterministic work in
  `scripts/`, output resources in `assets/`, and Codex metadata in
  `agents/openai.yaml` only when needed. Keep only durable eval or proof inputs.
- Do not add README, changelog, installation, quick-reference, or status files
  unless the skill's output requires one.
- A skill stands alone. Address other skills by name and link only its own
  bundled resources. Do not assume plugin instructions or other context loaded.

## Look up a section

Run the context map from a checkout with the locked Node dependencies.
Start with the task list. Read a task by address or outline its branch to
locate an example. Use tags when collecting a category across files.

```sh
node tools/context-map.mjs starter
node tools/context-map.mjs --plugin developer-tooling starter
node tools/context-map.mjs read source/skills/skill-primitive-authoring/SKILL.md#workflow
node tools/context-map.mjs outline source/skills/skill-primitive-authoring/references/progressive-disclosure.md#structure-a-bounded-read
node tools/context-map.mjs tags --limit 100
node tools/context-map.mjs search topic/authoring/layout kind/example
```

Repeat `--plugin` to select multiple plugins. By default the starter covers all
plugin closures, with a budget of 100 lines and 10,000 bytes. The map indexes
the root guide, skill entry points, agents, injected instructions and the
[authoring skill](../source/skills/skill-primitive-authoring/SKILL.md)'s references.
Required host loading and guide scope still apply.

The authoring skill pilots the [section limits](../source/skills/skill-primitive-authoring/references/progressive-disclosure.md#structure-a-bounded-read).
A violation stops generation. Elsewhere an asterisk marks an oversized task.
Use `outline FILE` to locate the original. Omit the asterisk from addresses.
No read can return a partial section.

Use `tags FILE#slug` for inherited and local tags. Use `tags` for exact counts.
Search accepts any listed tag or parent path, ignores case and returns each
address once. Omit the hash or quote it in the shell. The defaults allow 64
distinct tags (`--max-tags`), eight effective tags per section (`--per-section`)
and 12 results per page (`--limit`, up to 100). Follow `--offset` for more.

## Agents

- Store provider-neutral profiles in Markdown; adapters project them later. Each
  frontmatter value follows the YAML rule for [skills](#skills).
- The frontmatter keys of an agent are `name`, `description`, `delegation`, and `skills`.
  Write each at most once. An agent states no model, because a model name belongs to one
  host and every host gets the agent.
- `skills` lists the skills that the agent preloads, by their plain names. Write `skills:`
  alone on its line, then each name on its own line as `  - name`. The validator rejects
  every other form with `PRELOAD_FORM`.
- [One rule](../tools/agent-preloads.mjs) decides which names an agent can preload. Every
  plugin that composes the agent composes the skill too (`PRELOAD_NOT_COMPOSED`). The list
  names a skill once (`PRELOAD_REPEATED`). The skill's `invocation` is `IMPLICIT`
  (`PRELOAD_EXPLICIT_ONLY`), because Claude Code cannot preload a skill that blocks the
  model. The IR emitter applies the same rule to each plugin that it emits.
- Codex, Amp, and Pi cannot hold the list. Give each agent with a list one sentence that
  names its skills and tells it to read those that are not in its context. Then update
  `PRELOAD_FINDINGS` in [the xchg check](../docs/projection.md#check-xchgs-findings).
- A new agent, or another `delegation` role, changes what xchg reports too. State each
  change in `AGENT_FINDINGS`, in the same file.
- A preloaded `SKILL.md` enters the context of every run of the agent. List only the
  skills that each run needs.
- Reference concepts by repository-relative path, such as
  `source/concepts/type-safety/core.md`. Projection does not ship concepts, so
  an agent states its own checks and treats a concept as optional context.
- Review agents lead with findings by severity. Each finding names the object,
  criteria, evidence, baseline, and confidence. With no finding, say so and name
  the residual uncertainty.

## Hooks

- Store provider-neutral metadata in `*.hook.json` and adapter projections in
  adapter directories such as `source/hooks/codex/`. Keep executables at the
  hook root unless adapter-specific.
- A hook script can import a module beside it, such as
  [the shared tool call parser](../source/hooks/tool_call.py). Projection ships
  every such module with the script.
- xchg writes the Claude Code and GitHub Copilot hook files from the Codex adapter.
  Use only events, matchers, and fields that xchg models. The
  [xchg check](../docs/projection.md#check-xchgs-findings) fails when xchg's findings about a
  hook change. xchg has no finding for a hook that the emitter ships as a plain file.
  [The registration test](../tools/python_checks/test_registered_hooks.py) fails when the
  registered hooks of a host change.
- Declare related skills, agents, and concepts in `dependsOn` instead of
  embedding their guidance. Use a `RESOURCE` dependency for one executable or
  data file; use a `SKILL` dependency only when the procedure is required.
- Context injection uses a `SessionStart` adapter. Its script prints the
  [output form of each host](../docs/developers/hooks.md#output-forms-by-host).
  The script reads dependencies from the plugin that holds it. It needs no root
  variable from the host.

## Plugins and profiles

- Keep `plugin.json` small, declarative, and referential. Compose existing
  primitives with `LOCAL_SOURCE`, path `"./"`, and primitive paths such as
  `skills/<name>` or `hooks/<name>.hook.json`.
- Deliver session-wide policy through a context hook whose `dependsOn` names
  `instructions/` primitives; keep direct `instructions` empty. Leave full
  concepts in selectively loaded references.
- Give each catalog entry its own plugin directory. The validator rejects an entry
  whose name differs from the name in its `plugin.json`, so two entries cannot
  share one. xchg also rejects a published tree in which two plugins share a
  directory, or in which one plugin is inside another.
- Keep only `plugin.json` in a plugin directory. The validator rejects every other
  file there.
- Use only the keys of `PluginManifest` in [the source types](../tools/source-types.mts)
  in a `plugin.json`. The validator rejects every other key.
- Set `metadata.role` to `default`, `specialty`, or `advanced`, with exactly one
  default. Make `scope`, `dailyDriver`, and `notFor` specific to the user job.
- Reference each skill from at most one plugin. A `SKILL` reference counts in
  every field of `plugin.json` and in the `dependsOn` of every entry that the
  plugin's closure reaches. Only a hook's own `dependsOn` may still carry the skill
  into another plugin's closure.
- A profile may select shared agents and instructions, but must select each hook
  through one plugin across its full dependency closure.

## Resources

Use `RESOURCE` for one executable or data file when a consumer does not need the
skill's procedure. Keep it in the skill's `scripts/` or `assets/`, or in
`source/schemas/`. Resources exclude skill entry points, directories, symlinks,
and destination aliases, and depend only on resources. See
[workflow resources](../docs/workflow-resources.md).

## Generated output

Never edit generated provider output by hand. xchg publishes Codex output to
`.agents/plugins` on `main` and to the `harness/codex` branch.
xchg publishes GitHub Copilot output to `.github/plugin` on `main` and to the
`harness/github-copilot` branch.

## Checks

Run the [source graph checks](verification.md#source-graph). Also run syntax
checks for each touched hook executable, and for one plugin's composition:

```bash
uv run --locked --script source/skills/plugin-composition-authoring/scripts/check_plugin_composition --plugin <name>
```
