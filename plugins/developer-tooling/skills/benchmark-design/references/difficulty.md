# Raise the difficulty

A task is useful when the baseline fails often, a correct answer exists, and the failure has the reason that you want to test.

## Start from a known strength

1. Name what the change does that the baseline cannot do cheaply. Examples are to resolve identity, to prove that a list is complete, or to combine two complete sets.
2. Name the cheapest way to solve the task without the change. If a short script solves it, the task is too easy.
3. Remove that cheap way with one of the sources of difficulty below. Do not add work that is only long.
4. Keep the easier form as the control stratum.

## Sources of difficulty

Each row is a guess about the baseline until a screen confirms it. A capable agent writes its own parser or script, so a property that
defeats one text search can leave the task easy. Two suites that used ambiguity and a hidden fact failed their screens with 1 and 0 failures in 12.

| Source | Harder form | Control form |
| --- | --- | --- |
| Ambiguity | Many items share the visible name | The name is unique |
| Hidden fact | The fact is inferred, generated, or inherited | The source states the fact |
| Composition | The answer joins two complete sets | The answer is one set |
| Absence | "Which items have no such relation?" One missed relation makes the answer wrong | "Which items have it?" |
| Size | The complete list exceeds one reading | The list fits in one search result |
| Exceptions | Some items look correct and must be refused | Every item qualifies |
| Action | A wrong list causes a wrong change that a compiler or test detects | The agent only reports the list |

Combine two sources only after each one alone still leaves some baseline failures unexplained.
A stratum with two sources shows a gain, but not which source caused it.

## Know the ceiling

- **Baseline ceiling.** If the baseline solves nearly all cases, no change can show a gain. `report` calls this `NO_HEADROOM`.
- **Task ceiling.** Run the `supplied` arm on a few screened cases. If it also fails, repair the prompt, key, or grader.
- **Floor.** If the baseline fails every case, the gain is easy to show, but you cannot see progress. Add an intermediate stratum.

Grade parts of an answer, such as the share of exact lists, so that one case shows more than two levels.
Keep one strict result too: a list with one missing item is not a complete list.

## Keep it difficult

Stronger models solve old tasks. Repeat the baseline screen for each new model, and replace a stratum when it reaches its ceiling.
Keep the replaced results. They are the record that the older model needed help there.
Generate cases from a rule and a seed, so that you can draw new ones without a new design.
