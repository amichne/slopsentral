# Evidence

An opinion about how to work with agents is easy to write. This page separates what we measured from what we only believe.

## Measured

### Advice to read one section saves context on long pages

We gave an agent a long page and asked for facts from one section. We compared no advice, advice to list the headings and read a line range, and a special command for the same task.

| Advice | Context for each question | Cost |
| --- | --- | --- |
| List the headings, then read the line range | 22% less | 37% less |
| Use the special command | 19% less | 32% less |

Both forms of advice helped. The special command showed no advantage over the plain advice, and on short pages it cost more.
**What we did:** the skill does not tell agents to prefer the command.

Limits: 26 questions on long pages, one model, one host, and two repositories. [The full result](../guidance/skill-evals.md#measure-section-navigation) gives the design and the other groups.
