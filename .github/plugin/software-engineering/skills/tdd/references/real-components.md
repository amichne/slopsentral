# Real Components And Local State

Use real production components and explicit input values in unit tests.
Prohibit mocks, spies, and scripted stubs: each one repeats what its author believes about the collaborator.
Assert public results and state changes instead of scripted interactions.

## Programmable stand-ins

A real component does not give its rare states when a test asks for them. A full disk, a second process, a command that
dies, and a server that stops half-way need a stand-in that the test controls. Permit a stand-in only in one of these forms:

- **Pass-through.** It runs the real component, and changes only the calls that the test names. It cannot differ from the
  real component in any other call. [`fault_tool.py`](../scripts/fault_tool.py) does this for a command such as `git`.
- **Same contract.** One test suite runs against the fake and against the real component, and both pass. Without the real
  run, the fake is a mock.
- **Protocol peer.** It speaks the real protocol to the unchanged client. [`fault_network.py`](../scripts/fault_network.py)
  does this for HTTP and HTTPS.

A stand-in proves how the subject reacts to a state. Only the real component proves that the state has this form.
For a program that changes files, starts processes or uses the network, read [failure sweep](failure-sweep.md).

## Local state

Each unit-test invocation owns its subject, inputs, collaborators, scheduler, and mutable assertions.
Prohibit non-local state in instance fields, shared setup fixtures, singletons, global clocks, and scheduler overrides.
Keep helpers stateless with explicit inputs and fresh results.

Pass fixed values into pure decisions when time or randomness affects the result.
Use real library schedulers when scheduling is the mechanism under test.
Keep every scheduler and task scope local to the test invocation.

For external effects, use a separate integration test with real resources.
Use test-owned temporary directories, loopback services, databases, or subprocesses.
Bound their lifetime and cleanup. Do not depend on public services for a deterministic local test.
If the real dependency is unavailable, report the missing evidence instead of a result from a mock.

Choose the smallest faithful mechanism. A pure unit test does not need a running service.
An adapter integration claim needs the real adapter and its external protocol.
