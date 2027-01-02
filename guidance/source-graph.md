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
- Change a schema together with its producer, its consumer, and its accepted and
  rejected fixtures. A schema alone cannot establish that a referenced file exists;
  the graph resolver checks that.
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
  plugin description or `presentation`, or of the marketplace name, owner, or description, also run
  `python3 tools/toolchain.py run -- uv run --locked tools/generated.py --write claude-marketplace`.
- `source/skills/<name>/skill.json` declares the skill's facts under
  [their schema](../source/schemas/primitives/skill-facts.schema.json). Every
  skill needs one, because an absent file fails validation. Start from the
  [template](../source/templates/primitives/skill/skill.json.tmpl).
- To give a skill its own name, short description, or default prompt in the list of
  Codex, state a `presentation` in the `skills` entry of its plugin, with
  `displayName`, `shortDescription`, or `defaultPrompt`. The validator refuses it in
  every other place. xchg writes the `interface` of `agents/openai.yaml` from it for
  Codex, and reports the values for every other host. Put these findings in `tools/xchg_check.py`:
  `SHOWN_SKILLS` holds a skill that states all three values.
- `invocation` is `IMPLICIT`, or `EXPLICIT_ONLY` when only the user may select the
  skill. xchg writes the policy of each host from it: a key in the `SKILL.md`, or the
  `policy` of `agents/openai.yaml` for Codex. The validator rejects an authored copy of either.
  After a change of `invocation`, correct `EXPLICIT_SKILLS` in `tools/xchg_check.py`.
- Start `description` with `Explicit-only:` for an `EXPLICIT_ONLY` skill and for no
  other skill. The validator rejects a description that disagrees with `invocation`.
- The only frontmatter keys are `name` and `description`. Write each at most once, as
  a plain `key: value` line. The validator rejects every other line, such as a quoted key, a comment, or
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
  `scripts/`, and output resources in `assets/`. Keep only durable eval or proof inputs.
- Do not add README, changelog, installation, quick-reference, or status files
  unless the skill's output requires one.
- A skill stands alone. Address other skills by name and link only its own
  bundled resources. Do not assume plugin instructions or other context loaded.

## Look up a section

The ledger command lists and reads the sections of any Markdown page in the repository:

```sh
python3 tools/toolchain.py run -- slopsentral-knowledge outline guidance/source-graph.md
python3 tools/toolchain.py run -- slopsentral-knowledge read guidance/source-graph.md#look-up-a-section
```

Use them for one section of a long guide. Read a guide that governs your change in full.
[The skill](../source/skills/code-knowledge-base/SKILL.md#read-one-section) describes the output.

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
- Codex, Amp, and the prompt of Pi cannot hold the list. Give each agent with a list one sentence that
  names its skills and tells it to read those that are not in its context. Then update
  `PRELOAD_FINDINGS` in [the xchg check](projection.md#check-xchgs-findings).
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

- State each hook once, as xchg bindings in its `*.hook.json`. Do not add a hook
  file in the form of a host. Keep executables at the hook root unless they
  belong to one runtime, such as `source/hooks/amp/`.
- Start each command with `uv run --no-config --frozen --script "$XCHG_PLUGIN_ROOT/hooks/<script>"`
  and add only plain arguments. The validator rejects another form.
- The flags keep the user's uv settings away from a hook. With `--locked`, `exclude-newer`
  in a `uv.toml` stops each hook, and a host can then refuse every edit. With `--no-config`,
  uv looks for no settings file, and `--frozen` uses the lock file without a comparison.
  `portable-uv-policy.test.mjs` compares the lock file of each executable script instead.
- The scripts that a hook command starts accept uv 0.11.32, because they run on the machine of each user.
  All other scripts need uv 0.12.9. `hook-uv-minimum.test.mjs` runs each hook command with the real uv 0.11.32.
- A hook script can import a module beside it, such as
  [the shared tool call parser](../source/hooks/tool_call.py). Projection ships
  every such module with the script.
- xchg writes the hook files of Codex, Claude Code, and GitHub Copilot from the
  bindings, and refuses a field that it does not model. The [xchg check](projection.md#check-xchgs-findings) fails
  when xchg's findings about a hook change, also when a host loses one.
  [The registration test](../tools/python_checks/test_registered_hooks.py) fails when the
  hook files of a host change.
- Declare related skills, agents, and concepts in `dependsOn` instead of
  embedding their guidance. Use a `RESOURCE` dependency for one executable or
  data file; use a `SKILL` dependency only when the procedure is required.
- Context injection uses a `SESSION_START` binding. Its script prints the
  [output form of each host](hooks.md#output-forms-by-host).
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
- The validator lets two plugins select one hook, but no host can get such a graph.
  One Pi package installs every plugin, so the projection rejects the graph with
  `Pi needs one owner for each hook`.

## Resources

Use `RESOURCE` for one executable or data file when a consumer does not need the
skill's procedure. Keep it in the skill's `scripts/` or `assets/`, or in
`source/schemas/`. Resources exclude skill entry points, directories, symlinks,
and destination aliases, and depend only on resources. See
[workflow resources](workflow-resources.md).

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
