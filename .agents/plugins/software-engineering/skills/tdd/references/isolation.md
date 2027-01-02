# Test And Evaluation Isolation

Choose the lightest boundary that makes the focused check repeatable. Isolation
belongs around the subject under test; it is not a reason to make the agent write
parallel task descriptions, command scripts, or proof logs.

## Decision Table

| Boundary under test | Preferred isolation | Durable authority |
|---|---|---|
| Pure behavior | Normal unit test | Test source and runner result |
| Filesystem behavior | Test-owned temporary directory | Test assertions |
| Build plugin or build logic | Disposable project that the build tool's own test harness runs | Functional test and task outcome |
| Database, broker, or network service | Testcontainers or an equivalent lifecycle-managed fixture | Integration test and container configuration |
| Repository-wide agent task | Disposable Git worktree or copied fixture | External verifier and resulting diff |
| Untrusted or environment-sensitive agent evaluation | Per-sample container with bounded resources and network policy | Dataset sample, sandbox definition, scorer, and evaluation log |

Do not add Docker to a fast deterministic unit or compile check. A container
controls environment and effects; it does not improve a vague acceptance test.

## Stable Isolated Check

One behavior-change cycle has one check specification. A tracer bullet must
also exercise its named integration boundary; isolation must not replace that
boundary with a fake and then claim integration was proved.

1. Add the smallest check that expresses the desired public behavior.
2. Run it in the isolated fixture and observe the intended non-zero failure.
3. Change production code without changing the assertion, fixture, or check
   specification.
4. Run the same check and observe zero.
5. Refactor while it remains green, then widen only across affected contracts.

If setup changes the implementation, repairs the subject, or determines whether
the assertion runs, it is part of the test and must be controlled. Dependency
download, image build, authentication, and fixture provisioning failures are
infrastructure failures, not RED.

## Synthetic Users

A test that inherits the environment of its runner tests that person's computer. Start each test process with an empty
home directory and only the variables that the test names. Remove `GIT_DIR` and the other Git location variables, because a
Git hook sets them. Then run the subject again as users who differ: another Git configuration, no `HOME`, an ASCII
locale, a path with a space and a quote, and a file name that is not UTF-8.
[The failure sweep](failure-sweep.md) makes these users for a Python program.

## Git Repositories As Fixtures

A Git command can start a background process that changes the repository after the
command returns. On Git 2.43.0, `commit`, `fetch`, `merge`, and `rebase --apply`
start `git maintenance run --auto`. On Git 2.56.1, that process outlived `git commit`:
`.git/objects/maintenance.lock` was present in one listing and absent from the next.

When a test compares a repository directory (listing, modification times, content hash),
turn auto maintenance off in the environment of every process that the test starts:

```bash
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=maintenance.auto GIT_CONFIG_VALUE_0=false
```

If `GIT_CONFIG_COUNT` is already set to `n`, use index `n` for this entry and set the count
to `n + 1`. Child processes inherit the variables unless their environment is replaced. Git
clears them for the receiving side of a push to a local path, which runs `git gc --auto` on
Git 2.43.0: set `receive.autogc=false` in that repository. `git -c` reaches at most the
command that carries it and that command's children. Do not filter out the lock file, sleep,
or retry: maintenance can also replace loose objects with a pack.

## Containerized Agent Evaluation

Keep agent execution and scoring separate:

- The harness provisions a fresh repository state and container per sample.
- The task supplies the prompt, controlled files or setup, limits, and allowed
  capabilities.
- The agent changes only the disposable workspace.
- An external scorer runs deterministic repository-native checks and inspects
  the diff after the agent stops.
- The harness owns transcripts, timing, exit status, and cleanup.

This structure constrains wandering more effectively than asking the model to
self-report phases: the environment limits effects, the scorer owns success,
and the model cannot manufacture a passing evaluation record.
