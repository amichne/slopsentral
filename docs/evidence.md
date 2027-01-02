# Evidence

An opinion about how to work with agents is easy to write. This page separates what we measured from what we only believe.

## Measured

### Declared dependencies make changes complete

We gave an agent a repository of 130 small files and asked it to change one figure. Fourteen other files depended on that figure, up to five steps away. Each file said in its text what it depended on.

Every session had a registry and a command that lists what a change affects. Only the contents of the registry differed.

| The registry | Complete changes |
| --- | --- |
| Left out the affected files | 155 of 200 |
| Declared the affected files | 198 of 200 |

In a control, neither registry covered the change, and one had more unrelated entries. Complete changes were 78 and 76 of 100. A larger registry did not help. The entries for the change did.
**What to do:** declare the dependencies of the things that you change. A registry helps only with what it covers.

Limits: one small model at low effort, generated repositories, and a registry that was always correct. We did not test a registry that is out of date. [The full result](../guidance/skill-evals.md#test-a-claim-about-practice) gives the design and an earlier run with a flawed control.

### Advice to read one section saves context on long pages

We gave an agent a long page and asked for facts from one section. We compared no advice, advice to list the headings and read a line range, and a special command for the same task.

| Advice | Context for each question | Cost |
| --- | --- | --- |
| List the headings, then read the line range | 22% less | 37% less |
| Use the special command | 19% less | 32% less |

Both forms of advice helped. The special command showed no advantage over the plain advice, and on short pages it cost more.
**What we did:** the skill does not tell agents to prefer the command.

Limits: 26 questions on long pages, one model, one host, and two repositories. [The full result](../guidance/skill-evals.md#measure-section-navigation) gives the design and the other groups.

## Not shown yet

We built a test for each of these claims from [the principles](principles.md). In short trials, the agent without the practice completed every task, so there was nothing to improve and we did not run the comparison.

| Claim | Trials without the practice |
| --- | --- |
| A strict type checker makes Python changes more complete | 6 of 6 complete |
| A command for each item of a plan makes agents follow the plan | 12 of 12 complete |
| An instruction to reproduce the error first makes fixes hold | 12 of 12 complete |

On tasks this easy, a small model did not need the practice. This says nothing about harder tasks.
We still work this way, because these practices show a person that the work is correct. That reason is our judgment, and no measurement supports it yet.
