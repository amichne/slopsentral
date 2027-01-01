# Principles

An agent writes plausible work quickly. The hard part is to know whether the work is correct.
Each principle here moves that answer to a machine that gives the same answer each time.

They depend on each other. Verification loops are the base. Types, reproductions, and declared dependencies each make a loop faster or more exact. Limited authority keeps a wrong answer small.

## Close every loop with a check

An agent improves its work only when something tells it that the work is wrong.
Give each claim a check that can fail, and run that check before the agent says "done".

- **Red, then green.** The check must fail for the missing behavior before the change, and pass after it. A check that never failed has proved nothing.
- **The same check both times.** A different command after the change proves a different claim.
- **Real outcomes.** A missing tool, an empty test selection, and a timeout are neither red nor green. Report them as failures of the setup.

**Ask for it:** "Show me the check that failed, and the same check after the change."

## Move the check toward the compiler

The earlier a mistake is rejected, the less it costs and the fewer people must remember it.
Use the first level that can reject the mistake:

1. The type does not permit it.
2. A static rule rejects it.
3. A test fails.
4. A check at run time stops it.
5. A reviewer notices it.

This is also why type checking is worth its cost in a language such as Python. The agent gets an exact location and a reason in seconds, before a test runs.
A type check covers shape, and it does not cover meaning. The remaining decisions still need tests.

When the same defect returns, do not repair it again in one place. Add the rule that rejects the whole class, and prove the rule with a deliberate violation.

**Ask for it:** "Could the build have rejected this? If it could, make it."

## Reproduce before you repair

A fix without a reproduction is a guess that happens to compile. Work in this order, because each step needs the one before it:

1. **Known state.** Name the revision, the input, and the environment.
2. **Known error.** Produce the reported failure from that state, with the same message.
3. **Fix.** Change the cause that the reproduction shows.
4. **Proof.** Run the same reproduction. It now passes, and the other checks still pass.

If step 2 does not fail, stop. The state or the report is wrong, and a change would hide that.

**Ask for it:** "Reproduce the error first. Do not change code until you can show it."

## Declare every dependency

Most documentation is a set of pages held together by links. A link says that two things are related. It does not say that one breaks when the other changes.

Use one registry where each item has one owner and names what it depends on.
If a change to one thing can make another thing wrong, that relation must be declared. Then a machine can follow it.

| A loose link | A declared dependency |
| --- | --- |
| "See also the setup script" | This sentence depends on this function in the setup script |
| Breaks silently | Fails the build when the function changes |
| A reader finds the affected pages | A command lists the affected pages |
| Two copies can disagree | One owner; the other copies are generated |

Here is a real declaration from this repository:

```text
claim self-remove-preserves "Self-removal examines their recorded digests before deletion and preserves edited files."
  in docs/cli-reference.md#update-or-remove-the-command
  pins symbol tools/slopsentral.py::admit_command
```

If `admit_command` changes, the build fails until someone reads the sentence again and confirms or corrects it.
The same rule applies to the shipped assets: each plugin names its skills, agents, and hooks, and a missing or conflicting reference is rejected.

You can use this in your own repository. Repository Knowledge supplies it in the `code-knowledge-base` skill.

**Ask for it:** "Before you change this file, list everything that declares a dependency on it."

## Limit what one agent can decide

Parallel agents give speed only when their work cannot collide, and a report of success is a claim like any other.

- One owner for each decision, and one writer for each file.
- The reviewer is a different agent from the writer, and it looks for the case that breaks the claim.
- The combined result is checked again. Parts that pass separately can fail together.
- Publication is a separate permission.

**Ask for it:** "Who owns this file, and who checked the result?"

## State what you did not prove

A result is useful only with its limits. Report each check as passed, failed, skipped, or not run.
We apply this to these principles too: [the evidence page](evidence.md) shows which ones we measured, and what we do not know yet.
