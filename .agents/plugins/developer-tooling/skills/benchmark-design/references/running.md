# Run and stop a benchmark

A paid run fails most often for reasons that have nothing to do with the hypothesis. Each rule here removes one.

## Start from a decision

Write what you will do for each possible result before you build the cases. If every result leads to the same action, do not run it.
Choose the metric that the decision needs. When earlier runs show that the baseline succeeds, that metric is cost, or the task must change.

Before you invent harder tasks, sort the failures that you already have. Compare the failed and the solved cases on each property that
you can count, such as false matches, length of the answer, and number of files. Build the next suite on the property that separates them.

## Spend in small steps

Each step can stop the work, and costs less than the next one.

1. Give the baseline two or three cases, before you write the generator and the grader for a whole suite. Discard them.
2. Screen a few cases with the baseline alone. Write the rule that rejects the suite before the first session.
3. When a screen rejects two suites in a row, stop and return to the decision. The next idea has no better evidence than the last one.
4. Compare the arms only on a suite that passed.

## Rehearse without a model

- Run the report on made results for every planned pair, and on one stored result of each older run that it must read.
- Run each subject through its whole setup with the real runner: start, readiness, isolation, one command, stop.
- Keep the settings of a subject in a committed profile. A workaround in a shell script is lost when someone writes the next script.

## Make a stop cheap

- Write one result file for each subject and arm. A restart then repeats only what is not finished.
- Stop before a group of sessions when the money limit is reached, and never in the middle of a pair.
- When a setup fails, copy its log and state before the cleanup, and check that the copy belongs to the failed subject.
- Report the planned, finished, and missing pairs. Do not report a sum over finished pairs as the result of the plan.

## Measure time fairly

Run both arms with the same number of sessions beside each other, on the same machine. If one arm ran earlier under another load, do not
claim a difference in time. Report the start of a tool apart from the session, because only some users pay for it each time.

## Read more than the score

- Read the longest and the most expensive traces of the change, also when the answers are correct. They show what the tool costs its user.
- Look for a tool that will not call its answer complete. Agents then check again, and the saving is lost.
- Record defects of the tool that the setup finds. File them apart from the result: they are often worth more than the score.
- Find the fixed price of the change, such as instructions that every session loads. A control stratum shows it.
- Take each figure in a report from the result file with a command. A figure that someone typed can be wrong while every check passes.
