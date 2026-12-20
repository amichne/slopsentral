# Skills, agents, and shared guidance

Use these assets for task instructions and reusable policy.
[Plugins](composition.md) select them by reference.

## Skills

Each skill lives under `source/skills/<name>/` with a `SKILL.md` entry point.
Frontmatter names the skill and describes its trigger.
The body routes the task to a focused procedure and its references.

Keep details in `references/`, deterministic helpers in `scripts/`, and supporting files in `assets/`.
Bundle a file only when a consumer needs it.
A skill must remain useful without plugin text or automatic context hooks.

[Skill Primitive Authoring](../../source/skills/skill-primitive-authoring/SKILL.md) owns the authoring procedure.
[Model Instruction Design](../../source/skills/model-instruction-design/SKILL.md) defines behavior contracts for prompts, agent guidance, task briefs, and tool descriptions.
Model Instruction Design keeps existing authority, distinguishes evidence from hypotheses, and ties claims to the interface that the assessment exercises.
Its [provenance](../../source/skills/model-instruction-design/references/provenance.md) records the Amp source and local design choices.
[Promptfoo Eval Construction](../../source/skills/promptfoo-eval-construction/SKILL.md) turns review examples into scored cases.
Developer Tooling distributes these three skills.
The [source graph guidance](../../guidance/source-graph.md#skills) defines local conventions.

## Agents

`source/agents/` contains profiles for investigation, implementation and review.
Each agent declares its trigger, scope, exclusions, and returned evidence.
For example, [Schema Type Enforcer](../../source/agents/schema-type-enforcer.agent.md) reviews external contracts and the types that consume them.

Use an agent for a separate delegated result.
Use a skill for a procedure that the current agent applies.
A profile can opt into child dispatch with `delegation: read-only` or `delegation: writer`.
The projector maps those roles to tool lists in Claude Code and Pi.
Omit the field for an existing review prompt that needs no child registration in Pi.

## Dispatch parallel work

Install [Software Engineering](../cli-install.md#install) on Codex or Claude Code, or the aggregate on Pi.
Start a fresh session. Use the host's skill name followed by the assignment.

| Host | Skill | How the parent dispatches |
| --- | --- | --- |
| Codex | `$software-engineering:parallel-tracks` | Choose an advertised role or send its instructions and brief to an ordinary subagent. |
| Claude Code | `/software-engineering:parallel-tracks` | Select a plugin agent such as `software-engineering:impact-scout`. |
| Pi | `/skill:parallel-tracks` | Use [pi-subagents](../pi-install.md#parallel-work) for child sessions. |

Once you settle the contract, try an implementation request.

> Implement the importer and launcher updates in parallel. Give each writer its own files and tests. Keep the shared schema and generation with the parent. Have a reviewer challenge the upgrade result on the combined tree. Report untested targets. Leave publication to me.

Use [the handoff format](../../source/skills/parallel-tracks/references/handoff.md) for comparable returns.
The optional [wave checker](../../source/skills/parallel-tracks/references/wave.md) flags overlapping grants and missing reports.
It reads declarations. The parent must inspect actual changes. Use isolated working copies and host permissions when writes need enforcement.

### Named Codex roles

Some Codex clients discover plugin skills without registering plugin TOMLs as named roles.
The skill works with ordinary subagents in those clients.
To register the names in a local Codex client, locate the installed Software Engineering directory.
With the Slopsentral marketplace configured, `codex plugin add software-engineering@slopsentral --json` reports it as `installedPath`.
From that directory, review the three files and copy them into your personal agents directory.

```sh
dest="${CODEX_HOME:-$HOME/.codex}/agents"
mkdir -p "$dest"
for role in impact-scout slice-owner proof-reviewer; do
  cp -n "agents/$role.agent.toml" "$dest/"
done
```

The command preserves existing files. Check for existing definitions with the same role names before copying.
Restart Codex. These copies inherit parent permissions and disable apps.
You own the copies. Compare them after plugin upgrades and remove them separately if you stop using them.

## Instructions and concepts

`source/instructions/` owns the policies that context hooks supply to a host.
Software Engineering keeps [agent conduct](../../source/instructions/agent-conduct.md)
and [type-driven design](../../source/instructions/type-driven-design.md) always on;
the other instructions load only through standalone hooks.
The instruction summarizes the principles. The [Type-Driven Design skill](../../source/skills/type-driven-design/SKILL.md)
holds the [full rules](../../source/skills/type-driven-design/references/principles.md)
and applies them to code changes and reviews, including tasks that never mention types.

`source/concepts/` contains reusable semantic guidance.
For example, [Kotlin Code Correctness](../../source/concepts/kotlin-code-correctness/core.md) describes correctness rules for Kotlin code.
These instruction assets differ from the guides that explain this repository.
The [documentation practice](../documentation.md) keeps those guides' claims current.

## Templates and changes

`source/templates/primitives/` supplies scaffolds for skills, agents, and hooks.
A scaffold starts an asset. It does not establish its behavior.

Before an edit, inspect the existing consumer and nearby procedure.
After an edit, examine the source graph and run the helper's focused gates.
For prose, run the repository's prose assessment.
For decision cases, use the [evaluation procedure](contracts-and-evals.md#evaluation-layers).

Shared assets keep one source even when multiple plugins select them.
For example, Python Tooling belongs to both Software Engineering and Developer Tooling.
Use the [contribution guide](contribute.md#choose-the-smallest-gate) for commands.
