# What ships and when to expect it

You describe the outcome that you want. The agent selects the procedures.
This page names each kind of asset, its role, and the moment when you see it work.

## The kinds of asset

| Kind | Role | When you see it |
| --- | --- | --- |
| Skill | The procedure for one type of action, such as a test-first change or a pull request | The agent reads it before it does that action |
| Agent | A worker with one narrow job and limited tools | You ask to split work, or you ask for an independent review |
| Hook | An automatic step that the host runs at a fixed moment | At the start of a session, and before some edits and commands |
| Instruction | The rules that apply to all work | In every session, from the first message |
| Plugin | A set of the above that you install together | When you install or update |
| Profile | A named set of plugins for one type of work, for Codex | When you apply the same selection again |

Only Software Engineering has hooks and instructions. The other four plugins add skills, and Developer Tooling also adds two agents.

## Skills

A skill loads when its description matches the action, so you do not need to name it.
Name it when you want to be sure:

| Host | Example |
| --- | --- |
| Claude Code | `/software-engineering:tdd` |
| Codex | `$software-engineering:tdd` |
| GitHub Copilot | `/tdd` |
| Pi | `/skill:tdd` |

| When you ask for | Expect procedures for |
| --- | --- |
| New or changed behavior | Type design, then a check that fails first, then the change |
| A bug fix | A reproduction of the reported error, then the fix |
| The end of a repeated defect | A build rule that rejects the whole class |
| A commit, a push, or a pull request | Protection of your other changes, then delivery to the state that you authorized |
| A CI repair | Evidence from the failed run before a change to the workflow |
| Kotlin, Gradle, or IntelliJ work | Compiler proof, platform tests, and measured build changes |
| A schema, a CLI, Pkl, or a Python tool | A contract first, then the implementation |
| Documentation | Facts with a link to their source |

Two skills run only when you name them: `kotlin-gradle-validation` and `technical-writing`.
The [task catalog](../source/CATALOG.md) lists every skill with its trigger.

## Agents

| Agent | Job | Can edit files |
| --- | --- | --- |
| `impact-scout` | Trace one question through the code | No |
| `slice-owner` | Build one behavior and its tests | Yes, in the files that it was given |
| `proof-reviewer` | Look for the case that breaks a claim | No |
| `delivery-steward` | Take a finished commit to the pull request state that you authorized | Yes |
| `openapi-contract-rater` | Rate an API contract | Its job is review, but its tools are not limited |
| `schema-type-enforcer` | Review a change to a schema or a serialized record | Its job is review, but its tools are not limited |

The first four come with Software Engineering. The last two come with Developer Tooling.

### Split a task

Ask for a plan, a read-only survey, or an implementation. For example:

> Dispatch two readers to trace a proposed field rename. Check the producer and the installed consumers independently. Group the findings by version and propose file ownership. Stop before edits.

The main session keeps the decisions, the shared files, and the final check.
To ask by name, use `/software-engineering:parallel-tracks` in Claude Code, `$software-engineering:parallel-tracks` in Codex, or `/skill:parallel-tracks` in Pi.
Pi needs [one more package](pi-install.md#parallel-work) to run child sessions.

## Hooks

| Hook | Effect | What you do |
| --- | --- | --- |
| Session rules | Adds the conduct and type-design rules to each session | Nothing |
| Generated-file guard | Refuses an edit to a file that Git marks as `linguist-generated` | Change the source of that file, then generate it again |
| Skill route | Stops a matching edit or command once and names the skill to read | Nothing. The agent reads the skill and repeats the call |

All three run in Claude Code, Codex, and GitHub Copilot.
Pi and Amp get the session rules. The other two hooks do not run there.

The guard protects only files that your repository marks. Add a line such as this one to `.gitattributes`:

```text
/src/generated/** linguist-generated
```

## Your own rules

Put personal rules in `~/.config/slopsentral/instructions.md`. Every host adds them to the session rules.
Set `SLOPSENTRAL_USER_INSTRUCTIONS` to use another file.
Keep the file below 8 KiB. A larger file is skipped as a whole, with a warning.

## What installation does not do

- It gives the agent no permission to publish, deploy, or change your personal configuration.
- It does not prove that your host loaded the plugins. [Check the installation](cli-install.md#check-the-installation) after you install.
