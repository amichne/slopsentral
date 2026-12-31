# Can two agents work on this at once?

You want to rename a field. One consumer reads it from the source, and another reads it from a package that shipped last month.
You could ask one agent to check both, or send two and compare what they find.

Two agents help when each one has a separate question or its own files. They get in the way when they edit the same file.
The [`parallel-tracks` skill](../source/skills/parallel-tracks/SKILL.md) makes your agent decide who owns what before anyone starts.

## Ask for a survey first

> Dispatch two readers to trace a proposed field rename. Check the producer and installed consumers independently. Group the findings by version and propose file ownership. Stop before edits.

1. Your agent fixes the revision and the question, then gives each reader one part.
2. Each reader returns the files, symbols, and observations that it found, and what it couldn't check.
3. Your agent groups the results and settles any that conflict.
4. You get a proposal for who should edit which files. Nothing has changed yet.

## Then ask for the change

Once you settle the contract, ask for the implementation:

> Implement the importer and launcher updates in parallel. Give each writer its own files and tests. Keep the shared schema and generation with the parent. Have a reviewer challenge the upgrade result on the combined tree. Report untested targets. Leave publication to me.

The skill has three roles for its helpers:

| Role | What it does | Edits files |
| --- | --- | --- |
| `impact-scout` | Traces one question from its source to its consumers | No |
| `slice-owner` | Changes one behavior and its tests, in the files it was given | Yes |
| `proof-reviewer` | Challenges the weakest claim against the combined result | No |

Your main agent keeps the contract, the shared files, and the final checks.

## How do I start it on my host?

Install [Software Engineering](cli-install.md#install) on Codex or Claude Code, or the aggregate on Pi.
Start a fresh session. Use the host's skill name followed by the assignment.

| Host | Skill | How the parent dispatches |
| --- | --- | --- |
| Codex | `$software-engineering:parallel-tracks` | Use the [installed role instructions](#named-codex-roles) or a matching named role. |
| Claude Code | `/software-engineering:parallel-tracks` | Select a verified plugin agent such as `software-engineering:impact-scout`. |
| Pi | `/skill:parallel-tracks` | Use [pi-subagents](pi-install.md#parallel-work) for child sessions. |

Check the resolved profile's source, instructions and tools before using its name.
If it conflicts with the current role or you cannot verify it, give an ordinary subagent the current role instructions and brief.
If no suitable child is available, the agent reports that limit and does the work itself.

## Named Codex roles

Some Codex clients discover plugin skills without registering plugin TOMLs as named roles.
Find the enabled Software Engineering skill at `<plugin>/skills/parallel-tracks/SKILL.md` in the host's skill listing.
A saved installation receipt's `installedPath` also works if it matches the enabled version.
Do not reinstall for lookup. That can enable a disabled plugin.
For an ordinary subagent, read the full instructions from `<plugin>/agents/<role>.agent.md` and send them with the brief.

Personal registration is optional. Check for conflicting role names in personal and project configuration first.
If all three names are free, review the TOMLs and run the following from the verified plugin directory.

```sh
dest="${CODEX_HOME:-$HOME/.codex}/agents"
mkdir -p "$dest"
for role in impact-scout slice-owner proof-reviewer; do
  cp -n "agents/$role.agent.toml" "$dest/"
done
```

The command preserves existing files.
Restart Codex. These copies inherit parent permissions and disable apps.
Compare them against the installed TOMLs after each upgrade. Skip stale copies and remove them separately if you stop using them.

## What can go wrong?

A role file tells an agent what to edit. It doesn't stop the agent from editing something else.
The parent must inspect actual changes. Use isolated working copies and host permissions when writes need enforcement.

Use [the handoff format](../source/skills/parallel-tracks/references/handoff.md) for comparable returns.
The optional [wave checker](../source/skills/parallel-tracks/references/wave.md) flags overlapping grants and missing reports. It reads declarations only.
