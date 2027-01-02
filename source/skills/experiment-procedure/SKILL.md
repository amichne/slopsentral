---
name: experiment-procedure
description: Plan, run, and judge an experiment or an eval. Use before any measured comparison to write the intent, the data procedure, the hypotheses, and the limits for success and failure, and to build a simulated environment in which hours of work cost milliseconds.
---

# Experiment Procedure

Write down what would change your mind before you see the data.
Every experiment has the same five steps, and each step needs the one before it.

## Workflow

1. **Write the plan.** Copy [the example](assets/plan.json) and replace each value. Read
   [the plan](references/plan.md) to choose limits, guards, and a split of the data.
2. **Check and freeze it.**

   ```sh
   uv run --locked --script <skill-dir>/scripts/experiment_plan.py check plan.json
   ```

   `READY` prints a digest. Commit the plan before the first measured run. Git then shows the order.
3. **Develop on development data only.** Choose parameters, correct the harness, and run pilots there.
   When a pilot changes the question, amend the plan: write what you saw in `seenBefore`, check it again,
   and commit the new digest. An amendment after a look at the test data is a new experiment on new data.
4. **Run once on the test data.** Keep every planned run, also a bad one. Record each void or repeated run.
5. **Judge.** Each result file is one JSON object from metric to number.

   ```sh
   uv run --locked --script <skill-dir>/scripts/experiment_plan.py judge plan.json results.json --frozen DIGEST
   ```

`<skill-dir>` is the installed directory of this skill.

| Verdict | What you may say | What you do |
| --- | --- | --- |
| `SUPPORTED` | The claim holds for this data and these limits | Make the decision that the plan names |
| `REFUTED` | The effect is too small to matter here, or has the wrong sign | Do not ship it. Keep the result |
| `GUARD_BROKEN` | The gain is real, and it costs something that the plan protects | Do not ship it. Change the design, then start a new plan |
| `INCONCLUSIVE` | The value is between the limits | Do not ship it on this evidence. State the value |
| `NOT_MEASURED` | Nothing | Run the part that `missing` names |

## Make the run fast

No eval needs to run as long as the work that it studies. When the real work waits for builds, reviews,
or other people, read [simulated environments](references/simulated-environments.md) before you write a harness.
The agent sees real commands, real prices, and a clock. The effects are changes of a value in memory.

`benchmark-design` chooses arms, strata, and the number of cases when the experiment compares agents or tools.
`promptfoo-eval-construction` writes the cases for a decision that needs no environment.

## Completion

Report the digest, the verdict and the value of each hypothesis, and each amendment with its reason.
Report a refuted claim as clearly as a supported one. State the limits of the data beside the result.
