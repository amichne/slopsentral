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

`source/agents/` contains profiles for investigation, implementation, review and delivery.
Each agent declares its trigger, scope, exclusions, and returned evidence.
For example, [Schema Type Enforcer](../../source/agents/schema-type-enforcer.agent.md) reviews external contracts and the types that consume them.

Use an agent for a separate delegated result.
Use a skill for a procedure that the current agent applies.
Use one unquoted key per line.
The projector accepts `name`, `description`, `model`, `delegation` and `skills` once each.
A profile can opt into child dispatch with `delegation: read-only` or `delegation: writer`.
The projector maps those roles to tool lists in Claude Code and Pi.
Omit the field for an existing review prompt that needs no child registration in Pi.

### Preloaded skills

An agent can start with the full text of some skills in its context.
List their names under `skills`, one on each line:

```yaml
skills:
  - tdd
  - type-driven-design
```

[The source graph guide](../../guidance/source-graph.md#agents) gives the rules for a name.
For example, [Slice Owner](../../source/agents/slice-owner.agent.md) preloads `tdd` and `type-driven-design`.

| Host | What happens to the list |
| --- | --- |
| Claude Code, GitHub Copilot | The agent file states it in its `skills` field. |
| Codex, Amp | The host has no field for it, and the projection reports the loss as `DROPPED`. |
| Pi | The role prompt and the child profile have no field for it. The projection reports nothing. |

Each agent with a list also names its skills in its instructions.
On a host without the field, that sentence is the only instruction to read them.
The role profiles give the agent file tools and no skill tool, so the agent must find each skill file.

The list holds plain skill names.
Claude Code 2.1.358 preloads a skill of the agent's plugin by its plain name and by its qualified name, such as `software-engineering:tdd`.
Two sessions showed this on 2027-01-01.
In a probe plugin, an agent with the plain name and an agent with the qualified name each had the skill text in context.
In the Claude projection, Impact Scout, Slice Owner and Proof Reviewer had their listed skills in context, and the debug log had one `Preloaded skill` line for each skill of each agent.
No session has run Delivery Steward.
No session has tested GitHub Copilot.
If a host does not find the skill, the agent has only that sentence.
No host session has shown that an agent then finds and reads the skill.

### Delivery steward

[Delivery Steward](../../source/agents/delivery-steward.agent.md) carries one finished commit to the end state that its brief names.
It preloads `pull-request-lifecycle` and `github-ci-operations`.
It omits `git-change-flow`, because it edits and commits no file. It returns each needed change to the parent.

It needs a shell for `git` and `gh`, and only the `writer` role gives one.
That role also grants file edits. The rule against edits and commits is an instruction, and no host setting enforces it.
The parent compares the returned head SHA and checks `git status` in the worktree.
The [delivery brief](../../source/skills/parallel-tracks/references/handoff.md#delivery) gives the inputs and keeps the merge decision with the parent.

On Codex, `apps = false` turns off app connectors, such as a GitHub connector. It leaves the shell on, so the agent can still run `git` and `gh`.
Codex takes the sandbox and approvals of the child from the parent session.
Without network access there, the agent can inspect local Git state. It cannot push, read checks, open a pull request or merge.
No Codex session has tested this agent.

On Pi, the agent has the `writer` acceptance role, but it returns no patch.
No Pi session has shown how [Pi judges that result](../pi-install.md#parallel-work).

## Dispatch parallel work

Install [Software Engineering](../cli-install.md#install) on Codex or Claude Code, or the aggregate on Pi.
Start a fresh session. Use the host's skill name followed by the assignment.
Check the resolved profile's source, instructions and tools before using its name.
If it conflicts with the current role or you cannot verify it, give an ordinary subagent the current role instructions and brief.
If no suitable child is available, report that limit and do the work locally.

| Host | Skill | How the parent dispatches |
| --- | --- | --- |
| Codex | `$software-engineering:parallel-tracks` | Use the [installed role instructions](#named-codex-roles) or a matching named role. |
| Claude Code | `/software-engineering:parallel-tracks` | Select a verified plugin agent such as `software-engineering:impact-scout`. |
| Pi | `/skill:parallel-tracks` | Use [pi-subagents](../pi-install.md#parallel-work) for child sessions. |

Once you settle the contract, try an implementation request.

> Implement the importer and launcher updates in parallel. Give each writer its own files and tests. Keep the shared schema and generation with the parent. Have a reviewer challenge the upgrade result on the combined tree. Report untested targets. Leave publication to me.

Use [the handoff format](../../source/skills/parallel-tracks/references/handoff.md) for comparable returns.
The optional [wave checker](../../source/skills/parallel-tracks/references/wave.md) flags overlapping grants and missing reports.
It reads declarations. The parent must inspect actual changes. Use isolated working copies and host permissions when writes need enforcement.

### Named Codex roles

Some Codex clients discover plugin skills without registering plugin TOMLs as named roles.
Find the enabled Software Engineering skill at `<plugin>/skills/parallel-tracks/SKILL.md` in the host's skill listing.
A saved installation receipt's `installedPath` also works if it matches the enabled version.
Do not reinstall for lookup. That can enable a disabled plugin.
For an ordinary subagent, read the full instructions from `<plugin>/agents/<role>.agent.md` and send them with the brief.

Personal registration is optional. Check for conflicting role names in personal and project configuration first.
If all four names are free, review the TOMLs and run the following from the verified plugin directory.

```sh
dest="${CODEX_HOME:-$HOME/.codex}/agents"
mkdir -p "$dest"
for role in impact-scout slice-owner proof-reviewer delivery-steward; do
  cp -n "agents/$role.agent.toml" "$dest/"
done
```

The command preserves existing files.
Restart Codex. These copies inherit parent permissions and disable apps.
Compare them against the installed TOMLs after each upgrade. Skip stale copies and remove them separately if you stop using them.

## Instructions and concepts

`source/instructions/` owns the policies that context hooks supply to a host.
Software Engineering keeps [agent conduct](../../source/instructions/agent-conduct.md)
and [type-driven design](../../source/instructions/type-driven-design.md) always on.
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
