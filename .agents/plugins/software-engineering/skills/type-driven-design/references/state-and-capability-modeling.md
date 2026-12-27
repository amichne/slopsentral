# State And Capability Modeling

Use state-specific representations when legal facts or operations change across
a lifecycle. A transition accepts only its source state and returns its
destination state. State-specific data and operations exist only on the state
that supports them.

Use a capability-bearing value when authorization or another precondition has
been discharged. Possessing the required value should be evidence that the
caller may attempt the operation. Prefer separate commands or interfaces over
booleans that switch permission, mode, mutability, retry, or lifecycle behavior.

When static typestate is unavailable, centralize construction and transitions
behind a module or object API over a closed tagged state, then test the complete
transition graph. Do not scatter state guards or permission checks across
consumers.

## Prove a property through a graph

Write the precondition at the protected operation. Include every entry and
every edge that can reach it. Show that each entry establishes the fact and
each transition preserves or reestablishes it. At a join the guarantee must
hold on every incoming edge. For a cycle, prove it on entry and after one
arbitrary traversal. That covers any number of repetitions.

For example, an editor can send a checked document to a preview worker.
Forwarding the same immutable document preserves the check. A recovery
process that decodes a saved session introduces a new entry. A cached flag
cannot establish the property of the recovered content. Require the same
construction boundary there. If extensions can call the worker directly,
include those calls or limit the proof to the known graph.

Reject `call this first` protocols, boolean authorization gates followed by a
separate protected operation, nullable lifecycle fields, public setters that
bypass transitions, and capabilities inferred from ambient state.
