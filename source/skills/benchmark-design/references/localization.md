# Localize an effect

Use two independent divisions. Arms show which step of the work the change improves.
Strata show which property of a task makes the change useful.

## Divide by step: a ladder of arms

Each arm adds one thing to the arm before it, so each neighbouring pair is one contrast.

| Arm | Adds | A gain over the previous arm means |
| --- | --- | --- |
| `source` | Nothing: the usual tools | |
| `tool` | The tool and its normal instructions | The tool helps as people receive it |
| `guided` | One line that names the correct command | Agents do not find the command. Repair the instructions |
| `supplied` | The correct answer, without a tool call | The tool's answer is wrong, slow, or hard to read. Repair the tool |

If agents still fail with `supplied`, they cannot use a correct answer, or the grader or prompt is wrong.
Correct that first: no tool change can show a gain on those cases.

Add other arms for other factors, such as the format of a report or a request to act on it.
Compare two factors that can affect each other with all four combinations, and one contrast for each single change.

In each trace, also record the first step that failed: not called, called wrongly, answer incomplete, or answer not used.
This record explains a result. It does not replace a contrast, because the agent chose which step it reached.

## Divide by property: matched strata

Change one property of the task between two strata and keep the others alike.

1. Name the property that the mechanism depends on, such as the number of misleading search results.
2. Choose a target stratum with much of it and a control stratum with little of it.
3. Match the other sources of difficulty: size of the answer, number of files, wording, and subject.
4. Select cases by rule from the full inventory, with a recorded seed. Do not select them by hand.

Count the inventory from the answer key before you promise a number of cases. Divide each stratum by answer, and let its scarcest
group decide. An inventory of 183 functions looks like 9 cases of 20. If each case needs 12 functions with a use and only 14 have one, it is 1 case.

Take the answer key from two independent sources and set a limit for their disagreement before you look. Above the limit, sort the
differences by the side that has more, and find the reader that is wrong. Do not raise the limit. A side with no result at all is a format
that its reader does not know. In one suite, three repositories failed a limit of 2%, and each time a reader was wrong.

Before you stop a paid run as stuck, compare the clock with the start time of its process, and count the finished cases twice, some minutes
apart. An agent waits between its checks, and that wait looks like a stuck run. Each wrong stop pays for the same cases again.

If the target cases also have larger answers, a gain could come from either property. Make a third stratum, or match the size.

Use one case for each independent subject item. Ten questions about one class are closer to one case than to ten.
A repeat of a case makes its result more stable, but it does not add a case.

## Choose the metric for the claim

- When the baseline can fail, use a `bounded` metric, such as the share of exact answers.
- When the baseline succeeds at a price, use an `open` metric, such as cost. Always report correctness beside it.
- Treat a wrong answer that claims to be complete as its own metric. A refusal is a different and smaller failure.

If every case costs less, the count of wins is equal in all strata. `report` compares the size of the saving, so it can still find where the change helps most.
