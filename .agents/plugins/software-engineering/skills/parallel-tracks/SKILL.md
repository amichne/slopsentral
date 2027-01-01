---
name: parallel-tracks
description: Plan parallel work, dispatch agents with exclusive write ownership and combine their evidence. Use for a requested split, independent investigations or coordinated implementation.
---

# Parallel tracks

Keep one parent responsible for decisions, shared files, integration and the final answer.
Use only the authority already granted. Planning, dispatch, edits and publication are separate actions.

## Choose the smallest split

- **Plan** when asked for a design or split only. Return the dependency table and briefs. Stop before dispatch.
- **Survey** when pooling data. Partition by question or source. Use readers only. Agree on the revision, grouping key, units and denominator before starting.
- **Deliver** when implementing. Keep each behavior, its closest counterexample and focused tests with one owner. Handle a narrow local fix directly unless the user asks for independent review or delegation.

Read the repository instructions. Pin the base and record existing changes.
Extract decisions from the request, issue comments and current source.
Give each acceptance criterion an ID, one accountable owner, a decisive observation and the required target, such as an installed build.

## Assign a wave

Make a table with track ID, result, role, writable paths, exclusive resources, dependencies and proof.
Readers may overlap. Assign each file, directory subtree, mutable fixture, shared process and install prefix to at most one writer.
Keep shared contracts, wiring and regeneration with the parent by default.
Isolate concurrent builds or serialize their shared steps.

If a contract is unsettled, trace the producer and distant consumers with independent readers.
Settle the version, one accepted example, one refusal and compatibility before releasing dependent edits.
Combine overlapping edits or accept the first change and reassign the file in a later wave.
Never split a file by line range.

## Dispatch ready work

Before dispatch, use [the role and handoff guide](references/handoff.md) to verify the active profile, its tools and any required workspace isolation.
If the host cannot isolate concurrent writers when needed, run one writer at a time.
Pass only that assignment and its inputs. Respect the host limits. Keep delegation one level deep.
When several independent tracks are ready, dispatch them together.
If the host cannot delegate, say so and perform the bounded passes locally.

For a repeated wave, optionally [check ownership and collect reports](references/wave.md) with the bundled Node script.
Keep working files outside the product tree. The parent handles the files for readers.

Resolve requests for new paths or contract changes centrally. Resume only the affected tracks.
If the contract or base changes, identify dependent reports and recheck their claims.

## Reconcile and finish

Group observations by criterion and target. Deduplicate identical observations.
Resolve conflicts with the smallest discriminating check or show both results and the remaining question.
For surveys, report search coverage and unknowns. Never sum overlapping populations.

For delivery, compare actual diffs and new files with the starting state and each grant.
Rerun the full gate on every commit that a writer reports, because a report of "gate passed" can cover only the last one.
Preserve unrelated edits. Integrate in dependency order, regenerate once and test across owners on the combined tree.
Have an independent reader challenge the least supported claim when review is in scope.
A repair moves the head, so when review is in scope, review the repair's own diff again. Limit that review to the new commits and give the reader the exact claims.
The [handoff guide](references/handoff.md#brief) gives the evidence for this rule.

To delegate an authorized push, pull request or merge, send the accepted commit with [the delivery brief](references/handoff.md#delivery).

Report the result, evidence by criterion and remaining decisions.
Name the exact tree or build, command or source, observation and any failed, skipped or unrun checks.
Keep a criterion open when evidence covers a different target. Recommend closure only after every required criterion is proved.
