# Concurrent changes

Several workers that change one repository at the same time need one order. Messages between them cost time,
and each worker that decides alone starts runs that a later push or landing makes useless.
`change_lane.py` reads the open changes and Git, and names the next step for one branch.
Each worker runs it for its own branch, and all of them get the same order.

## Run it

```sh
uv run --locked --script "<path-to-this-skill>/scripts/change_lane.py" \
  --repo OWNER/NAME --branch <branch> --base <trunk> --check "<required check>" --wait 60
```

Repeat `--check` for each check that the base branch requires. Until all of them reported, the change is not green. `reason`
names each one that never reported, so a wrong name is visible.

Run it before the first push, and again after each step. `--wait MINUTES` reads again each minute
while the step is `WAIT`. It only reads: you run the printed `commands`.
Start it in a checkout of the repository, or pass `--directory`. Exit code 2 and `NO_EVIDENCE` mean that it cannot decide.

| `type` | Next action |
| --- | --- |
| `OPEN_DRAFT` | Push and open a draft |
| `FIX` | Correct every finding, failed check, and conflict in one push. Answer each finding in its thread |
| `WAIT` | Do nothing. Another change, a check, or the review comes first. The reason says when a reviewer must look again |
| `REBASE` | Rebase one time onto the named base, and push |
| `MARK_READY` | Mark the change ready. The first full run starts here |
| `LAND` | Get a merge verdict, then merge |
| `DONE` | Stop |

`LAND` can list `unchecked`: landings that your checks do not include. Read them. When your change uses
something that one of them changed, rebase and push first. A dependency between two directories is visible only there.

The command reads review threads, approvals and change requests. A thread stays open until the author of the change
answers in it: a push or a resolved thread without an answer does not count. It cannot read a review that has no
thread, or a comment in the conversation. Read those before `LAND`.

When Git refuses the push of a `REBASE` step, the remote branch has a commit that your checkout never held, such as an
accepted suggestion. Fetch, add that commit to your branch, and push with `--force-with-lease=<branch>:<SHA>`, where the
SHA is the remote head that you just included. A cherry-pick has another SHA, so the printed push refuses it again.

A rebase onto a change that was rewritten can bring back a commit that it removed. Compare `git log origin/<base>..HEAD`
with your own commits before the push.

A green change that does not land for an hour no longer holds the changes behind it, nor does one that waits for a person.

## Conditions

- **Checks must not run for a draft.** Without this rule, a draft saves nothing.
  With GitHub Actions, give the jobs `if: github.event.pull_request.draft == false` and add `ready_for_review` to the event types.
  GitHub counts a skipped check as passed. Give each required job a name that contains an expression, such as
  `${{ github.event.pull_request.draft && 'Not run for a draft: ' || '' }}Check Python`.
  GitHub lists the name of a skipped job without evaluating it, so a draft never reports the required name.
  Otherwise a merge can land between "ready for review" and the start of the new run.
  Open one draft afterward, and confirm that GitHub reports its merge as blocked.
- **The command must know what the checks test.** By default it counts only the landings that the head holds.
  Pass `--tested merge` when every required check tests the merge into the base, which is what
  `actions/checkout` gives a `pull_request` workflow without a `ref`. Do not pass it when one of them checks out the head.
- **Checks must run for a pull request whose base is another branch.** A filter such as `branches: [main]` leaves an
  upper layer without checks, and it then waits without end.
- **Each worker must push to this repository.** The command leaves out changes from forks, because no change can
  stand on a branch of a fork.
- **The `github/gh-stack` extension must be available**, because `gh pr merge` on an upper layer merges only into the
  branch below it. [Remote stacks](remote-stacks.md) has the REST form of the same merge.
- **Each worker must be allowed to merge the changes below its own one.** A stack lands from its top as one unit.
  When only a person may merge, stop at `LAND` and report the top change.
- **Every worker in the repository must use it.** One that pushes by another order makes the others rebase.

Each layer still needs its own [merge verdict](../SKILL.md#merge-verdict). `gh stack merge` cannot name the commit that may
land. To exclude a push between the verdict and the merge, use the REST form with its `sha`.

## Evidence and limits

Three agents worked at once in a simulated repository, in 18 pairs with shared work. Against agents without
instructions, the command used 37% fewer runner minutes. The price was 15 more minutes until a change landed, on average.
No landing broke the trunk and no change was lost. Runner minutes and waiting minutes together fell by 16%.

- For independent changes with one push, it saves runner minutes and lands later. The sum stays about the same, so skip it there.
- The same order as written steps saved as much, but 3 of 24 groups broke the trunk. Use the command.
- Agents that knew only the price of each run and wait saved runner minutes, and then spent the gain on messages and waits.
- The agents worked with checks that test the merge. Scripted runs with checks of the head alone saved as much.
- The simulation had one host and one model. A merge on GitHub needs the extra `gh stack link`, which it did not charge.
