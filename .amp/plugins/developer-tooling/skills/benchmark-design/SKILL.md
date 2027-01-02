---
name: "benchmark-design"
description: "Design or review a benchmark that compares agents, tools, prompts, or skills. Use to separate controls from the hypothesis, choose strata, isolate the effect of one change, raise the difficulty of tasks, set the number of cases, or decide where to invest from results."
---

# Benchmark Design

A useful benchmark answers two questions: does this change help, and where?
Design both answers before the first run. Use `promptfoo-eval-construction` to write the cases and assertions.

Use `experiment-procedure` for limits and guards on a single claim, or to simulate work that takes hours.

## Separate the control from the hypothesis

Write each part in the design file. Copy [the example](assets/design.json) to start.

| Part | Meaning | Rule |
| --- | --- | --- |
| Held | What stays equal in every arm | Name the model, subject revision, and prompt by exact identity |
| Factor | What the experiment changes | Two arms in one contrast differ in exactly one factor |
| Stratum | A group of cases with one reason to be hard | State the mechanism in one sentence |
| Target stratum | Where the hypothesis predicts a gain | Predict `GAIN` before any run |
| Control stratum | Where the same mechanism is absent | Predict `NONE`; the baseline must still be able to fail here |
| Contrast | One arm against another, on one metric | Each contrast tests one hypothesis |

An arm without the change shows that the change helps.
A control stratum shows why it helps: if the gain also appears there, the stated mechanism is not the explanation.

## Workflow

1. Write the decision that each result leads to, and the hypothesis as "CHANGE improves METRIC on CASES because MECHANISM".
   Read [running](references/running.md) before you build cases or start a paid run.
   If you cannot name a case where the mechanism is absent, the hypothesis is too broad to test.
2. Choose arms and strata. Read [localization](references/localization.md) to divide one effect
   into discovery, tool quality, and use of the answer, and to build matched strata.
3. Choose tasks. Read [difficulty](references/difficulty.md) when the baseline solves most cases,
   or to turn a known strength into harder tasks.
4. Get the answer key from a source that no arm uses. Compare it with a second source, and settle each difference in the subject.
5. Write the failure rate below which you reject a target stratum. Then screen a few cases of each stratum with the baseline arm only, and use the rate to set the number of cases:

   ```sh
   uv run --locked --script <skill-dir>/scripts/benchmark_design.py plan \
     --baseline-fails 6/12 --repaired 0.8 --broken 0.05 --tests 3
   ```

   `<skill-dir>` is this skill's installed directory. `--tests` is the number of target strata in all contrasts.
   A small screen gives a rough failure rate. Run `plan` again with a rate that the screen also permits, such as one failure in six after two in six, and tell the person who pays what the lower rate would need.
   The plan covers `GAIN` only. In a simulated pass or fail metric, `LOCALIZED` needed as many cases when the control did not move, and about 1.5 times as many when the change also repaired 30% of the control failures.
   One target stratum and its controls can have 400 cases together.
   Discard the screened cases. Never keep only the cases that the baseline failed, because a second run would then improve by chance.
6. Run `check DESIGN`. Correct each problem. `READY` prints a digest; commit the design and the digest before the first run.
7. Prove that the change reached the agent, and that no arm can read the key. Open the key from inside the isolation of each arm before the first paid run.
   On Linux, a Landlock policy hides files without root or mounts, which some hosted containers refuse. On macOS, use a `sandbox-exec` profile.
   Inside it, also try to change the shared inputs, and run a here-document in each shell: an isolation that breaks ordinary commands changes the result.
   Also run one command of each kind that the instructions of the change recommend. A check with a single command does not show that the others work.
   Include a shell loop and a variable, because a permission rule for one command can refuse both.
   Then run every planned case in every arm, in a mixed order, and record the calls that the host refused.
   When refusals differ between arms, correct the isolation, freeze the design again, and repeat all arms.
8. Run `report DESIGN RESULTS --frozen DIGEST`.
   `RESULTS` is a Promptfoo `.json` report or a file of tab-separated rows.
   For Promptfoo, label each prompt with its arm, set `metadata.caseId` on each test, and return each metric as a named score.

## Read the report

| Result | Next action |
| --- | --- |
| `GAIN` and `LOCALIZED` | The mechanism has support. Repeat on another subject before a general claim |
| `GAIN`, and the control is `MOVED` | The change helps for another reason too. Find it before you explain the gain |
| `GAIN` and `ELSEWHERE` | The control cases gain more. Direct the work there |
| `NO_HEADROOM` | The tasks are too easy. Compare the failures that you have before you choose another stratum; do not add cases of the same kind |
| `CONTROL_NO_HEADROOM` | The baseline solved too many control cases, and `LOCALIZED` compares only unsolved ones. Use a harder control |
| `NOT_SHOWN` | No conclusion. It is not evidence that the change has no effect |
| `LOSS` | Read those traces first |

Strata with the prediction `UNKNOWN` have no claim. Use them to write the next hypothesis, and test it on new cases.

## Completion

Report the digest, the subjects, each result with its counts, and each void or repeated run.
Limit every claim to the strata, models, and subjects that ran.
A benchmark that targets known strengths shows how large they are. It does not show the average effect on ordinary work.

[Provenance](references/provenance.md) holds the evidence for these rules and its limits.
