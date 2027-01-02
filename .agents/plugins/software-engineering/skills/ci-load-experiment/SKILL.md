---
name: ci-load-experiment
description: Measure where the CI time of a repository goes, and prove that another arrangement of changes, runs, or landings lowers it for the same load. Use for CI cost, merge order, stacked changes, rebase churn, work held back before a merge, or a comparison of landing policies on recorded history.
---

# CI Load Experiment

A change of CI is an improvement only when the same changes land with less cost, and not much later.
This skill records the real load once. Then it replays that load through other policies in less than a second.

Use `experiment-procedure` to write and freeze the plan. Use `github-ci-operations` to change a workflow,
and `pull-request-lifecycle` to deliver one change.

## Workflow

1. **Choose the repositories and the period.** Take every repository that the decision affects, and drop one
   only by a rule that does not look at its cost. Use the older days for development and the newest for the result.
2. **Record the load.** Days are UTC, and `--until` is the first day outside.

   ```sh
   uv run --locked --script <skill-dir>/scripts/ci_load.py collect --provider github \
     --repository OWNER/NAME --since DAY --until DAY --cache DIR --output load.json
   ```

   The command reads the provider and a bare clone, and writes one record. A record holds no path, person, or text.
   For another CI provider, or to check a price, read [the load record](references/load-record.md).
3. **See where the time goes.** Run `ci_load.py hours load.json...`. Compare the part on the default branch with the
   part on changes, and the content pushes with the pushes that only moved a base.
   Do not start with the cause that people name. In one studied week, pushes that only moved the base used
   about 2% of the runner time, and the default branch used about 48%.
4. **Look for work that was held back.** Run `ci_load.py held load.json...`. It finds changes that were written before
   a landing and opened directly after it, from Git times only, and compares the count with chance.
   Read [evidence from Git](references/git-evidence.md) before you explain a push or a wait.
5. **Write the hypotheses and freeze the plan.** Read [policies](references/policies.md) for the policies, what each one
   costs, and the guards that each one needs. Include the policy that people propose, even when you expect it to fail.
6. **Choose the waits on the development days.** Run `ci_load.py replay` with some values for
   `--patience`, `--hold`, and `--quiet`. Then fix them in the plan.
7. **Replay the test days once, and judge.**

   ```sh
   uv run --locked --script <skill-dir>/scripts/ci_load.py replay load.json... \
     --since DAY --until DAY --patience MINUTES --hold MINUTES --quiet MINUTES > results.json
   ```

8. **Test behavior apart from load.** A replay shows what a policy saves when everybody follows it. Whether agents
   follow it needs sessions in a simulated repository, which `experiment-procedure` describes.
9. **Measure after the change.** Record a new period and compare the cost of one landed change, because the load differs.

`<skill-dir>` is the installed directory of this skill.

## Completion

Report the repositories, the period, the landed changes, and the runner hours that the replay covers.
For each policy, report the saving, the mean and the 90th percentile of the delay, the time until a landing is
verified, and the verdict. Name the assumptions. A saving without its delay is half a result.
