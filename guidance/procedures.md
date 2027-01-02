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

[Skill Primitive Authoring](../source/skills/skill-primitive-authoring/SKILL.md) owns the authoring procedure.
[Model Instruction Design](../source/skills/model-instruction-design/SKILL.md) defines behavior contracts for prompts, agent guidance, task briefs, and tool descriptions.
Model Instruction Design keeps existing authority, distinguishes evidence from hypotheses, and ties claims to the interface that the assessment exercises.
Its [provenance](../source/skills/model-instruction-design/references/provenance.md) records the Amp source and local design choices.
[Promptfoo Eval Construction](../source/skills/promptfoo-eval-construction/SKILL.md) turns review examples into scored cases.
[Benchmark Design](../source/skills/benchmark-design/SKILL.md) checks that a comparison can prove its hypothesis and shows where an effect is.
[Experiment Procedure](../source/skills/experiment-procedure/SKILL.md) freezes the hypotheses and limits of a run, judges its results, and shows how to simulate hours of work in milliseconds.
Developer Tooling distributes these five skills.
The [source graph guidance](source-graph.md#skills) defines local conventions.

## Agents

`source/agents/` contains profiles for investigation, implementation, review and delivery.
Each agent declares its trigger, scope, exclusions, and returned evidence.
For example, [Schema Type Enforcer](../source/agents/schema-type-enforcer.agent.md) reviews external contracts and the types that consume them.

Use an agent for a separate delegated result.
Use a skill for a procedure that the current agent applies.
Use one unquoted key per line.
The projector accepts `name`, `description`, `delegation` and `skills` once each.
A profile can opt into child dispatch with `delegation: read-only` or `delegation: writer`.
The projector maps those roles to tool lists in Claude Code, GitHub Copilot and Pi.
Omit the field for an existing review prompt that needs no child registration in Pi.

### Preloaded skills

An agent can start with the full text of some skills in its context.
List their names under `skills`, one on each line:

```yaml
skills:
  - tdd
  - type-driven-design
```

[The source graph guide](source-graph.md#agents) gives the rules for a name.
For example, [Slice Owner](../source/agents/slice-owner.agent.md) preloads `tdd` and `type-driven-design`.

| Host | What happens to the list |
| --- | --- |
| Claude Code, GitHub Copilot | The agent file states it in its `skills` field. |
| Codex, Amp | The host has no field for it, and the projection reports the loss as `DROPPED`. |
| Pi | The child profile names the skills, and the agent reads each text itself. The role prompt has no field for the list. The projection reports both. |

Each agent with a list also names its skills in its instructions.
On a host without the field, that sentence is the only instruction to read them.
The role profiles give the agent file tools and no skill tool, so the agent must find each skill file.
With Pi 1.12.0 and pi-subagents 0.91.0, a child starts with the name, description and location of each skill that its profile names.
A run of xchg with a scripted model provider showed this on 2027-01-01.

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

[Delivery Steward](../source/agents/delivery-steward.agent.md) carries one finished commit to the end state that its brief names.
It preloads `pull-request-lifecycle` and `github-ci-operations`.
It omits `git-change-flow`, because it edits and commits no file. It returns each needed change to the parent.

It needs a shell for `git` and `gh`, and only the `writer` role gives one.
That role also grants file edits. The rule against edits and commits is an instruction, and no host setting enforces it.
The parent compares the returned head SHA and checks `git status` in the worktree.
The [delivery brief](../source/skills/parallel-tracks/references/handoff.md#delivery) gives the inputs and keeps the merge decision with the parent.

On Codex, the agent file sets no limit on tools.
Like every role file, it [turns off app connectors](projection.md#xchg-and-the-slopsentral-policy), such as one for GitHub.
No run has measured the effect of this setting.
Codex takes the sandbox and approvals of the child from the parent session.
Without network access there, the agent can inspect local Git state. It cannot push, read checks, open a pull request or merge.
No Codex session has tested this agent.

On Pi, the agent has the `writer` acceptance role, but it returns no patch.
No Pi session has shown how [Pi judges that result](../docs/pi-install.md#parallel-work).

## Dispatch parallel work

Install [Software Engineering](../docs/cli-install.md#install) on Codex or Claude Code, or the aggregate on Pi.
Start a fresh session. Use the host's skill name followed by the assignment.
Check the resolved profile's source, instructions and tools before using its name.
If it conflicts with the current role or you cannot verify it, give an ordinary subagent the current role instructions and brief.
If no suitable child is available, report that limit and do the work locally.

| Host | Skill | How the parent dispatches |
| --- | --- | --- |
| Codex | `$software-engineering:parallel-tracks` | Use the [installed role instructions](#named-codex-roles) or a matching named role. |
| Claude Code | `/software-engineering:parallel-tracks` | Select a verified plugin agent such as `software-engineering:impact-scout`. |
| Pi | `/skill:parallel-tracks` | Use [pi-subagents](../docs/pi-install.md#parallel-work) for child sessions. |

Once you settle the contract, try an implementation request.

> Implement the importer and launcher updates in parallel. Give each writer its own files and tests. Keep the shared schema and generation with the parent. Have a reviewer challenge the upgrade result on the combined tree. Report untested targets. Leave publication to me.

Use [the handoff format](../source/skills/parallel-tracks/references/handoff.md) for comparable returns.
The optional [wave checker](../source/skills/parallel-tracks/references/wave.md) flags overlapping grants and missing reports.
It reads declarations. The parent must inspect actual changes. Use isolated working copies and host permissions when writes need enforcement.

### Named Codex roles

Some Codex clients discover plugin skills without registering plugin TOMLs as named roles.
Find the enabled Software Engineering skill at `<plugin>/skills/parallel-tracks/SKILL.md` in the host's skill listing.
A saved installation receipt's `installedPath` also works if it matches the enabled version.
Do not reinstall for lookup. That can enable a disabled plugin.
For an ordinary subagent, read `developer_instructions` in `<plugin>/agents/<role>.agent.toml` and send them with the brief.

Personal registration is optional. Codex registers each role file below `agents` in its home.
Check for conflicting role names in `config.toml` and in project configuration first, because the installer does not read them.
Then run [the installer](../tools/install_skill.py) from a checkout of this repository.

```sh
tools/install_skill.py --agents software-engineering
```

Without a plugin name, `--agents` installs the roles of every plugin.
The destination is `agents` below `--codex-home`, `CODEX_HOME`, or `~/.codex`, in that order.
The installer checks every file before it writes, and it writes all of them or restores the earlier files.
It gives each file one status:

| Status | Meaning |
| --- | --- |
| `installed` | The file is new. |
| `unchanged` | The file already has these bytes. |
| `replaced` | `--force` replaced a different file. |
| `kept` | The file defines a role that the plugins do not have. The installer never changes or removes it. |
| `no-role` | The file does not parse or has no name. The installer never changes or removes it. |

A `leftover` line names a staging directory that the installer could not remove after a complete install. Remove it.

These states stop the run with exit status 1:

| Code | Cause |
| --- | --- |
| `AGENT_DIFFERS` | A file with the same path has other bytes. Compare the two, then use `--force` to replace yours. |
| `ROLE_NAME_CONFLICT` | Another file below `agents` defines the same role name. `--force` does not change this. |
| `AGENT_TARGET_NOT_A_FILE` | A directory or a special file is in the place of an agent. |
| `ROLLBACK_INCOMPLETE` | A write failed, and so did a restore. Each `changed` line names a file to repair, and `recovery` names the directory with the previous files. |

Do not run two installers on one home at the same time.
The installer overwrites a file that appears after its check, also without `--force`.

Restart Codex. Codex CLI 0.180.0 registered the six roles of the plugins from a home that the installer filled.
A start of `proof-reviewer` and of `slice-owner` there carried the instructions of its file.
These copies inherit parent permissions.
Each role file of Software Engineering ends with a `[features]` table that sets `apps = false`.
[No run has measured its effect](projection.md#xchg-and-the-slopsentral-policy) on the tools of an app connector.
Run the command again after each upgrade. Remove a `kept` role yourself if you stop using it.

`tools/install_skill.py <skill>` copies one skill below `skills` in the same home.
Both forms copy only files that the lock of the Codex tree proves.
The published tree in the checkout serves while it is the projection of that checkout, and this needs no network.
Two records prove it. Its lock names the current state of `source/`, and no file in `tools` except a test differs from the commit that published the tree.
In each other state, the installer runs [the projection](projection.md#runtime-and-commands), which needs its tools.
Such a state is a change that is not published, or a shallow clone without that commit.
Without the tools it stops with `PROJECTION_FAILED`, and `--tree .` selects the published tree without this proof.
The `tree` line of the report names the tree: `published`, `projected`, or `supplied` for a directory that you give with `--tree`.

`tools/install_skill.py <skill> --check` compares an installed skill with the tree and writes nothing into the home.
It reports `unchanged`, or the code `SKILL_DIFFERS` or `SKILL_NOT_INSTALLED`, or the code of another failure.
An added file, a link, and another executable bit are differences. `--force` replaces the whole directory of the skill.

## Instructions and concepts

`source/instructions/` owns the policies that context hooks supply to a host.
Software Engineering keeps [agent conduct](../source/instructions/agent-conduct.md)
and [type-driven design](../source/instructions/type-driven-design.md) always on.
The instruction summarizes the principles. The [Type-Driven Design skill](../source/skills/type-driven-design/SKILL.md)
holds the [full rules](../source/skills/type-driven-design/references/principles.md)
and applies them to code changes and reviews, including tasks that never mention types.

`source/concepts/` contains reusable semantic guidance.
For example, [Kotlin Code Correctness](../source/concepts/kotlin-code-correctness/core.md) describes correctness rules for Kotlin code.
These instruction assets differ from the guides that explain this repository.
The [documentation practice](documentation.md) keeps those guides' claims current.

## Templates and changes

`source/templates/primitives/` supplies scaffolds for skills, agents, and hooks.
A scaffold starts an asset. It does not establish its behavior.

Before an edit, inspect the existing consumer and nearby procedure.
After an edit, examine the source graph and run the helper's focused gates.
For prose, run the repository's prose assessment.
For decision cases, use the [evaluation procedure](skill-evals.md).

Shared assets keep one source even when multiple plugins select them.
One plugin references each skill: Python Tooling belongs to Developer Tooling only.
Use the [contribution guide](contribute.md#choose-the-smallest-gate) for commands.
