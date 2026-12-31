# Skills, agents, and shared guidance

Use these assets for task instructions and reusable policy.
[Plugins](composition.md) select them by reference.

## Skills

Each skill lives under `source/skills/<name>/` with a `SKILL.md` entry point.
Frontmatter names the skill and describes its trigger.
The body routes the task to a focused procedure and its references.
`skill.json` declares who may select the skill.

Keep details in `references/`, deterministic helpers in `scripts/`, and supporting files in `assets/`.
Bundle a file only when a consumer needs it.
A skill must remain useful without plugin text or automatic context hooks.

[Skill Primitive Authoring](../../source/skills/skill-primitive-authoring/SKILL.md) owns the authoring procedure.
[Model Instruction Design](../../source/skills/model-instruction-design/SKILL.md) defines behavior contracts for prompts, agent guidance, task briefs, and tool descriptions.
Model Instruction Design keeps existing authority, distinguishes evidence from hypotheses, and ties claims to the interface that the assessment exercises.
Its [provenance](../../source/skills/model-instruction-design/references/provenance.md) records the Amp source and local design choices.
[Promptfoo Eval Construction](../../source/skills/promptfoo-eval-construction/SKILL.md) turns review examples into scored cases.
[Benchmark Design](../../source/skills/benchmark-design/SKILL.md) checks that a comparison can prove its hypothesis and shows where an effect is.
Developer Tooling distributes these four skills.
The [source graph guidance](../../guidance/source-graph.md#skills) defines local conventions.

## Agents

`source/agents/` contains profiles for investigation, implementation and review.
Each agent declares its trigger, scope, exclusions, and returned evidence.
For example, [Schema Type Enforcer](../../source/agents/schema-type-enforcer.agent.md) reviews external contracts and the types that consume them.

Use an agent for a separate delegated result.
Use a skill for a procedure that the current agent applies.
Use one unquoted key per line. The projectors accept `name`, `description`, `model` and `delegation` once each.
A profile can opt into child dispatch with `delegation: read-only` or `delegation: writer`.
The projector maps those roles to tool lists in Claude Code and Pi.
Omit the field for an existing review prompt that needs no child registration in Pi.

## Dispatch parallel work

[Can two agents work on this at once?](../parallel-work.md) covers the prompts, the roles, and each host's skill name.

### Named Codex roles

Some Codex clients need [a manual step](../parallel-work.md#named-codex-roles) before they list the roles by name.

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
One plugin references each skill: Python Tooling belongs to Developer Tooling only.
Use the [contribution guide](contribute.md#choose-the-smallest-gate) for commands.
