# Simulated environments

An eval of agents waits for two things: the model, and the world. Only the model must be real.
Replace the world with a value in memory and a clock that commands move.

## Contract

- **The agent sees a true situation.** Commands have their real names, arguments, and error texts. Each answer
  shows the time. The prompt states each price: how long a command, a build, or a review takes, and what it costs.
- **Time is charged and never slept.** A build of 20 minutes adds 20 to the clock.
- **The command set is closed.** An unknown command returns the list of commands. It never returns a guess.
- **The code under test is the shipped code.** Give the world an adapter for the real decision function,
  so that the eval cannot pass for a copy.
- **Each scenario has a seed.** The same seed gives the same world in every arm.

## Several agents at once

Each agent has its own clock. An effect happens only when no other active agent has an earlier clock.
So the order of events follows simulated time, and a slow model answer changes nothing.
[`simulated_time.py`](../scripts/simulated_time.py) has this clock and a local MCP server with one `terminal` tool.
Import it, or copy it beside your harness:

```python
clock = Clock({"ada": 0, "ben": 5})

def terminal(agent: str, command: str) -> str:
    with clock.spend(agent, minutes_of(command)) as now:
        return world.run(agent, command, now)

with serve("Run commands in your repository.", terminal) as address:
    ...  # connect agent "ada" to f"{address}/ada"
```

Call `clock.finish(agent)` when a session ends, also after a failure. The other agents wait for it otherwise.

## Model only what the claim needs

Keep the smallest state that can show the mechanism and its damage. For changes to one repository, a tree from
region to edits is enough: two heads conflict when both changed a region, and a build fails for a named
combination of edits. Take the sizes and frequencies from records of real work, and write their source in the plan.

Add the damage on purpose. A world in which the new rule cannot fail gives no evidence. Include the case that
the rule does not see, and the stratum in which it has nothing to gain.

## Prove the world before you pay for a model

1. Write one fixed policy for each arm, and run every development scenario with it. This needs no model.
2. Run several hundred seeds. Look for endless waits, orders that depend on the thread, and changes that never finish.
3. Measure the real time of a scripted episode, and give it a limit in the plan.
4. Read the trace of one episode in each arm, command by command.
5. Run one pilot with the model on a development seed. Read where it ignores the instructions or exploits the price.

Report the real time of the world and the time of the model separately.
A scripted gain shows that the rule can work. Only model sessions show that agents follow it.

Also run the shipped command once against the real service, for reading only. The world replaces the adapter,
so no simulated episode can find a fault there. One such run found a request with an unescaped check name.

When a guard breaks, trace each bad episode to the rule that permitted it before you correct anything.
Then run the corrected rule on several hundred new scripted seeds. In one experiment, two bad
episodes of the model showed two faults of a rule, and the scripted runs then showed a third one.

## Limits

A simulation proves a mechanism at the stated prices. Replay recorded load to show the size of the effect in
real work, and name the assumptions that the replay adds.
