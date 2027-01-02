# The plan

## Write each part

| Key | Question that it answers |
| --- | --- |
| `intent` | What do we want to know? |
| `decision` | What will we do for each verdict? If every verdict leads to the same action, do not run the experiment |
| `seenBefore` | What did we already see? A hypothesis that only repeats it gets no evidence from this run |
| `data.source` | Where do the data come from, and for which period or cases? |
| `data.procedure` | How do we collect, classify, and price them? Which part is for development, and which for the result? |
| `data.held` | What is equal in every arm? |
| `data.excluded` | What do we leave out, by a rule that does not look at the result? |
| `data.assumptions` | What must be true for the conclusion, although we do not test it? |
| `stop` | When does the collection end, whatever the result is? |
| `hypotheses` | What do we claim, why, and at which values is it true or false? |

## Choose the limits

- Set `success` at the smallest effect that pays for the change. Set `failure` at the effect below which
  nobody would want it. The space between them is an honest "we do not know".
- Write `because` as a mechanism. Then add a case in which the mechanism is absent: an effect there
  means that something else causes the gain.
- Give each gain a guard for what it could damage: lost work, later results, a broken base, a higher price elsewhere.
- Put every cost that the decision weighs into the metric. An agent or an optimizer that knows one price
  finds the plan that hides the cost in the other one. Agents that knew only the price of CI put every change
  into one stack. They saved runner time and landed the last change much later.
- Compare with what people do today. A baseline that already knows the price of the experiment answers another question.
  One order command saved 9% against agents that knew the price, and 19% against agents that heard nothing.
- Bound every metric, and reject a value that cannot occur. One count of missing changes reached -1,
  because a repair landed twice. So the damage in the baseline looked like a gain.
- State a hypothesis that you expect to fail when people believe it. A refuted belief is a result.

## Split the data

Use the older part for development and the newer part for the result. A parameter that you choose on the
test data makes the result a description of that data.

For a simulated environment, give the development and the test scenarios different seeds.
Run no scripted or model arm on a test seed before the plan is frozen.

## Amend without cheating

An amendment is honest when the test data are still unseen. Add what you learned to `seenBefore`, keep the
older hypotheses as they were written, and add new ones. Commit the amended plan with its reason.

When you find a fault in a metric after the result, keep the verdict that the frozen plan gave, and say why it is wrong.
Correct the metric, freeze a new plan, and repeat the comparison on unseen data.
