# Provenance

The rules come from the evaluation records of [Kast](https://github.com/amichne/kast/tree/main/experiments), a tool that gives agents compiler facts about Kotlin.

| Rule | What the records show |
| --- | --- |
| Screen for headroom | 172 tasks were removed after a strong model solved 200 of 205 attempts with and without the tool |
| Separate discovery from quality | An arm with one line that names the command separated a skill defect from a tool defect |
| Plan with a lower failure rate too | A screen found 2 failures in 6 cases, so the plan asked for 26. The baseline then failed 3 of 26, and the hypothesis on correct answers got `NO_HEADROOM`. At that rate the plan asks for 68 |
| Use new cases after a screen | One comparison shared 9 of its 20 cases with the screen that led to its change |
| State every rule in the prompt | A reliability gain of 11 cases to 0 fell to 5 to 0 after the prompt stated its rules |
| Prove that the change reached the agent | One arm of 96 sessions was void because a configuration conflict stopped the tool |
| Open the key from inside the isolation | A hosted container refused the mounts that one harness needed, before any paid run. A Landlock policy hid the key without root in another container, and opening the key showed it when one path was left out of the policy |
| Try writes and here-documents inside the isolation | One sandbox passed its read check, but a review found that Landlock before version 3 lets a session empty a read-only file. On macOS 15, `/bin/sh` ignored `TMPDIR` and failed on each here-document until the profile permitted its file |
| Run each recommended kind of command inside the isolation | One readiness check ran only the query command. It passed while three commands that the skill recommends failed, because the isolation hid their script together with the skill text |
| Compare the key with a second source | In one review, four of four differences between the tool and the key were errors in the key |

On 2026-12-30, `benchmark_design.py` read two stored Sonnet runs again. Each had four strata of six cases, and tool and source arms.
Six cases cannot support a separate claim for three target strata: each needs seven.
With common names as the only target and rare names as the control, the saving was localized in the first subject (median 69% against 20%, p = 0.031).
The second subject did not show it (p = 0.22). In both subjects the control also moved.
Those predictions were written after the runs, so this result tests the command and does not support the hypothesis.

## Limits

All of this evidence comes from Kotlin tasks and mainly two repositories.
The exact tests do not depend on the language, but no benchmark in another language has used this skill yet.
No model run has measured whether this skill makes an agent design a better benchmark.
