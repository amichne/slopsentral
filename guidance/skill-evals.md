# Skill evals

Use the decision suite for choices under supplied instructions.
Use the execution suite for tool-backed tasks with pinned fixtures and independent host evidence.
Keep both results separate from offline controls.
Use the [session audit tool](../docs/session-audit.md) to examine Pi, Claude Code, and Codex history.

| Evidence surface | Source owner | Entry point | Evidence limit |
| --- | --- | --- | --- |
| Decision cases | `source/evals/promptfoo/cases.mts` | `npm run eval:skills` | Supplied instructions and choices, without tools or automatic routing |
| Writing revisions | `source/evals/promptfoo/revisions.mts` | `npm run eval:revisions` | Supplied writing skill against a no-skill control, graded by fixed lexical checks |
| Automatic discovery | `source/evals/promptfoo/discovery.mts` | `npm run eval:discovery` | Claude Code with its usual settings in a disposable repository; the trace shows which skill loaded and when |
| Field discovery | `source/evals/promptfoo/discovery.mts` | `npm run eval:discovery:field -- <transcripts>` | Stored Claude Code sessions graded by the same rules, without a model call |
| Section navigation | `source/evals/promptfoo/navigation.json` | `npm run eval:navigation` | Claude Code answers from one named Markdown page, with three forms of reading guidance |
| Claims about practice | `source/evals/claims/` | `npm run eval:claims` | Claude Code changes a generated repository with and without one practice, and a hidden check grades the final tree |
| Offline controls | `tools/promptfoo/smoke.ts` and unit tests | `npm run check:evals` | Synthetic answers exercise the grader and pipeline |
| Plugin execution | `source/evals/promptfoo/execution/` | `npm run eval:execution` | Ready fixtures, real turns, and independent effects evidence |
| Concurrent changes | `source/evals/concurrent-changes/` | `tools/concurrent_changes.py` | Three agents in a simulated repository with simulated time. The prices come from recorded load |
| Guidance routing | `source/evals/routing-bench/` | `tools/routing_bench.py` | Native routing from root guidance to the owner and its checks, without task execution |

Each case runs with supplied skill text and a control that omits it.
The five execution definitions contain 48 scenarios.
A missing fixture produces nonpassing `BLOCKED_SETUP` without a model call.
No tracked fixture registry establishes live execution results.

## Concurrent changes

`source/evals/concurrent-changes/` holds one frozen plan and one result for each question. The plans ran in this order, and each one names what was seen before it.

| Plan | Question | Verdict |
| --- | --- | --- |
| `plan.json` | Which landing policies lower the recorded CI load, and does the first order command help agents that know the price? | Settled runs and no repeated work `SUPPORTED`. The order alone and the shared run `REFUTED`. The command `GUARD_BROKEN` |
| `plan-corrected-lane.json` | Does the corrected command help the same agents? | `INCONCLUSIVE` |
| `plan-forms.json` | Which form helps agents that hear nothing: a price, a written order, or the command? | Price `INCONCLUSIVE`, both others `GUARD_BROKEN`. One guard counted wrongly |
| `plan-lane-confirmation.json` | Does the command help on new scenarios, with the correct count? | `SUPPORTED` |

Each result file feeds `experiment_plan.py judge` with the digest that `check` prints for its plan.
A scripted run needs no model, and its episodes take about 30 milliseconds each:

```sh
python3 tools/concurrent_changes.py scripted --seeds 5-20
python3 tools/concurrent_changes.py agents --seeds <unseen> --arms silent lane \
  --model <model> --limit-usd 15 --output <directory>
python3 tools/concurrent_changes.py score <directory> --against silent
```

After the last run, the command got the GitHub commands that link and land a stack. Scripted runs before and after that change differ by 0.2 points of saving.
A later review found that the simulated host compared only the directories of one layer, while the command compares those of the whole stack. With the same comparison, 8,000 scripted episodes save 33.5% of the runner minutes, and 34.3% before. The model runs used the earlier host, so their saving can be about one point too high.
In every model run, the checks test the merge into the base branch. The same scripted episodes with checks of the head alone also save 33.5%.
A review after the last run found errors in the replay and its records. The replay removed runs of pushes that could hold new work, let a change land before a parent that waited, charged no new run to a change that waited for its parent, priced some of these runs as a cancelled one, and did not wait for the end of these runs. The records counted 19 runs twice, because two changes used one branch, and they compared final heads to find conflicts, also when a change had been rebuilt on the other one.
`first-rule.json` has the corrected values. Two verdicts of `plan.json` changed from `INCONCLUSIVE` to `REFUTED`: the order alone saves 2.7% of the runner time, and 13.9% with a shared run on the default branch. If each doubtful push was only a resolved conflict, they would save 3.5% and 14.8%, which changes no verdict. The other verdicts stay the same. The later plans use no replay result.
Use new seeds for a new plan. Seeds 1 to 199, 201 to 204, 301 to 306 and 401 to 406 are used.

## Start a decision run

Use Node.js 22.22.0 or later and the locked dependencies.
Prepare the checkout before a live run:

```sh
npm ci
npm run check:evals
codex login status
```

If no login exists, run `codex login` before the live command.
The SDK uses the existing login when `OPENAI_API_KEY` and `CODEX_API_KEY` are absent.
Those variables select API authentication when present.
Keep credentials outside tracked files and reports.

Run the live suite and view its result:

```sh
npm run eval:skills
npm run promptfoo -- view
```

The [suite owner](../tools/promptfoo/suite.mts) selects `gpt-6-sol`, low reasoning effort, and concurrency of two.
Budget two model calls per selected case for one run.
Each case starts a fresh thread in an empty, read-only workspace.
Shell tools, web search, network access, host discovery, plugins, and apps stay off.

In the default `paired` mode, the prompt supplies the skill and case-selected references.
The control receives neither. The model must use the supplied evidence without tools.
The [runtime adapter](../tools/promptfoo/runtime.mts) creates a temporary Codex home and links the existing login file.
It excludes personal configuration and removes its temporary directory on normal process exit.

The command disables telemetry, update notices, sharing, and response caching.
The JSON report uses `.promptfoo/results/latest.json` under the ignored report tree.
The local viewer keeps earlier runs. Save a named report for a comparison:

```sh
npm run eval:skills -- --output .promptfoo/results/baseline.json
npm run eval:skills -- --filter-pattern 'tdd:'
npm run eval:skills -- --filter-pattern 'session-c'
npm run eval:skills -- --filter-prompts 'Loaded skill'
npm run eval:skills -- --repeat 3
```

Assertion failures and provider errors return nonzero status.
An authentication error, timeout, or malformed output needs diagnosis before attribution to a skill.

## Read the decision result

The [case catalog](../source/evals/promptfoo/cases.mts) owns each scenario, choices, expected answer, rationale, and routed references.
Cases include core engineering decisions, session regressions, CI evidence scenarios, and model instruction design.
Keep additions in this owner instead of a parallel campaign runner.

The [grader](../tools/promptfoo/grade.mts) compares the exact selected IDs with the independently authored expected set.
It rejects missing, extra, invented, duplicate, and malformed choices.
The explanation needs at least 20 characters. The grader does not assess its meaning.
Read explanations before you accept a baseline.

Each row records the skill path and content digest, supplied task digests, case-set digest, and grader digest.
`referenceSources` records every explicitly supplied reference and its digest.
The `sha256:` prefix preserves public content hashes through promptfoo's secret filter.
Provider settings, outputs, and token usage also belong to the result.

Compare runs only after their sources, cases, settings, and evidence match.
An equal paired score shows no measured decision benefit from the skill.
A decision score does not prove automatic routing, successful edits, compiler results, or native host consumption.
A single run does not establish a stable improvement.

Decision adaptations of earlier execution rubrics do not replay those tasks or transform historical ties into improvement claims.

## Compare type-driven design guidance

Use the same tasks to compare the current guidance with a previous revision.
The third prompt omits all guidance.
The default decision suite still compares one skill with the control.

The comparison supplies each revision's policy, Type-Driven Design, Semantic Ratchet, and the relevant reference.
Three cases also supply the Kotlin design or review skill from the same revision.
For revisions before [the skill split](https://github.com/amichne/slopsentral/pull/213), omit the absent skill from the archive.
The runner then reads the references from Semantic Ratchet, including proof discipline for cases that now use total functions.
This measures the combined change. It cannot isolate the effect of one file.

Start from a checkout with the baseline in its Git history.
The following commands use 216 calls for decisions and 36 for design sketches.

```sh
prior="$(mktemp -d)"
git archive c1ed455e8c529b0714af696eb9cb85f4c576abe1 -- \
  source/instructions/type-driven-design.md source/skills/semantic-ratchet \
  source/skills/type-driven-design source/skills/kotlin-design-practices \
  source/skills/kotlin-review | tar -x -C "$prior"
SLOPSENTRAL_DESIGN_BASELINE="$prior" SLOPSENTRAL_DESIGN_FORMAT=decisions \
  npm run eval:skills -- --repeat 3 --output .promptfoo/results/type-driven-design-baseline.json
SLOPSENTRAL_DESIGN_BASELINE="$prior" SLOPSENTRAL_DESIGN_FORMAT=sketches \
  npm run eval:skills -- --repeat 3 --output .promptfoo/results/type-driven-design-sketches.json
```

Check the source paths and hashes in `candidateSources` and `baselineSources` before comparing results.
Use the same case and grader hashes for decisions and the same question text for sketches.
Promptfoo marks a sketch complete when the provider responds. Only manual review scores the design.

### Check a proposed implementation

The Kotlin format asks for a standalone source file for each sketch.
It keeps the questions and guidance identical. One repetition adds 12 calls.

```sh
SLOPSENTRAL_DESIGN_BASELINE="$prior" SLOPSENTRAL_DESIGN_FORMAT=kotlin \
  npm run eval:skills -- --output .promptfoo/results/type-driven-design-kotlin.json
```

The runner collects source text. It never runs a model's program.
Review each response and save its exact text in a separate disposable directory as `Proposal.kt`.
Compile each file in isolation with `kotlinc -Werror Proposal.kt -d proposal.jar`.
Record the compiler version, case, prompt, and diagnostic. Count any repair as a different attempt.
Score the design separately. A program can compile while still allowing a forbidden call.

Compile a real caller from another module. Construct a valid input and each required result without adding a privileged factory.
Then try the nearest misuse. For example, try to enqueue an empty batch or capture a private handle in a caller-supplied reader.
For the cache case, add a subtype, then complete the dispatcher with a required handler.
Check that each unchanged policy fails at its own call site.
Use the [reference implementations](../source/concepts/type-safety/core.md#reference-map) to examine the same obligations independently.
The repository compiles those examples during source validation.

### Where the cases came from

The original comparison kept five existing decisions and added six design and six refactoring cases.
The cases adapt these changes to smaller problems.

| History | What the case tests |
| --- | --- |
| Konditional [schema binding](https://github.com/amichne/konditional/commit/d2b4c8f8976ea438a09d17765a020306c592bf7b) and [snapshot export](https://github.com/amichne/konditional/commit/63da329fcc2f13f720de990b82f08c371a4815b5) | Reuse a rule across registries, preserve missing evidence through negation, and reject lossy exports. A paired case changes absence to a confirmed fact. |
| xchg [projection locks](https://github.com/amichne/xchg/commit/36e89e2982394748d761b57effe6da9c112bae4b) | Distinguish a missing legacy lock from a present lock with a wrong executable bit. |
| Attributed [failed commands](https://github.com/amichne/attributed/commit/7d6d47ba41bf777cda2484134e0923e28a4ebf62) and [merge reconstruction](https://github.com/amichne/attributed/commit/0aed72812a0201695f6419949dc305fddaeb5a31) | Preserve edits after failure and require one note entry to witness both path and content. |
| Kast [refresh plans](https://github.com/amichne/kast/commit/a1ea42d1037aad5832ba28935d917a7580fedceb) and [profile changes](https://github.com/amichne/kast/commit/14fb80dc1997bb8e34d56cfe36d7418a02c6cbac) | Reuse root selection while refreshing contents and bind toolchains again when the profile changes. |

Two Kotlin refactors ask which callers must change when a sealed hierarchy grows.
A branch for every `Hit` can silently accept a new subtype even when the compiler considers the match exhaustive.

Seven more decisions separate a complete proof from a partial one.
`design-preserving-cycle` and `design-recovery-entry` differ by a recovery path that can forge an otherwise checked input.
`design-proof-remainder` separates a required first element from the decoder's handling of escaped delimiters.
`design-callback-escape` follows a private handle into a caller's implementation.
`design-inhabited-outcomes` asks whether any adapter can construct the promised outcomes.
`design-owner-crossing` tries to pass a handle between two instances of the same type.
`design-dependent-receipt` checks that a save result requires a successful observation.
Two Kotlin decisions check who can construct a plan and who can supply an implementation.
Run them separately with `npm run eval:skills -- --filter-pattern 'kotlin-nested-construction|kotlin-substitute-plan'`.

### Score the sketches

Shuffle the responses and hide the prompt labels before scoring.
Award one point for each property the answer shows. Accept equivalent designs.
A complete sketch needs all three points. A claim about compiler behavior needs an API that would enforce it.

| Sketch | First point | Second point | Third point |
| --- | --- | --- | --- |
| Schema binding | One portable recipe requires a typed fact or capability. | Each receiving registry binds its own descriptor at setup. | Inspection and evaluation use data, with no author callback per request. |
| Partial effects | Observe the final state after success and after either command fails. | Retain independent command and observation results, including simultaneous failures. | A caller can attribute observed writes after failed tests and distinguish a failed read from an empty diff. |
| Cache policy | One shared classifier handles each leaf. | Each client chooses per leaf and preserves its existing behavior. | After the dispatcher gains a leaf, both clients must choose how to handle it. |
| Recovery | The worker receives a nonempty batch with total access to its first job. | Both entry points establish that property and every retry preserves it. | Static evidence covers the worker. Boundary tests cover malformed or empty input. |

## Add a decision regression

Use [Promptfoo Eval Construction](../source/skills/promptfoo-eval-construction/SKILL.md) to turn review examples into cases in the same pull request.
Match each example to a case in `source/evals/promptfoo/cases.mts`, or add the missing decision.
Use a stable ID for a concrete failure pattern.
When the case changes meaning, change its ID.
Keep the expected answer and rationale outside the rendered prompt.
Include a legal choice and its nearest plausible error.
Distribute correct choices across positions.

If the decision needs a bundled procedure, declare its skill-relative paths in `references`.
A missing reference fails the harness. The report records the supplied bytes.
Run the offline controls before the focused live case:

```sh
npm run check:evals
npm run eval:skills -- --filter-pattern 'your-case-id'
```

The offline command type-checks the configuration and sends synthetic answers through the real promptfoo pipeline.
For every case, the grader must accept the expected choices and reject an omitted choice and an extra choice.
The [unit tests](../tools/tests/promptfoo-core.test.mjs) also toggle choices to expose a permissive grader.
Normal CI uses these controls without credentials or model calls.
A passing offline result establishes the harness contract only.

## Run writing revisions

The revision suite measures whether Controlled Technical Writing changes what a model writes.
Each [revision case](../source/evals/promptfoo/revisions.mts) supplies a passage with stock patterns, the facts a revision must keep, and the claims it must omit or mark.
Each case runs under two prompts:

- **Loaded skill:** the skill and its grounding reference.
- **Without skill control:** no skill text.

To measure a candidate reference, add a third prompt that supplies it and compare the two skill prompts.
The skill's [provenance](../source/skills/controlled-technical-writing/references/provenance.md#editorial-guidance) records the examples reference that was measured this way and removed.

The [suite owner](../tools/promptfoo/revision-suite.mts) selects `gpt-6.1-sol`, `gpt-6.1-terra`, and `claude-sonnet-5-5`, each at low effort.
The [CLI providers](../tools/promptfoo/cli-providers.mts) run one turn through the installed `codex` and `claude` commands.
The bundled Codex SDK cannot select those Codex models for a ChatGPT login.
Both providers exclude personal configuration, tools, plugins, MCP servers, and web search.
Codex uses the same temporary home as the decision suite.
Command lookup skips `node_modules/.bin`, which holds the older Codex CLI that the SDK bundles.

```sh
npm run eval:revisions -- --repeat 2
npm run promptfoo -- view
```

Budget one model call for each case, prompt, model, and repetition. Two repetitions make 96 calls.
The JSON report uses `.promptfoo/results/revisions.json`.

The [grader](../tools/promptfoo/grade-revision.mts) reports five named checks.
A revision passes only when every check passes:

- `keptFacts`: each required fact appears, in one of its accepted spellings.
- `noNewNumbers`: no number appears that the passage does not contain.
- `noAddedFirstPerson`: the revision adds no "I" or "my".
- `noForbidden`: no listed hedge, promotion, or conversational residue remains.
- `claimsOmittedOrMarked`: each listed claim is removed, or its sentence marks the gap.

The checks are lexical. They do not judge readability, tone, or whether a reader understands the text.
Each case carries an accepted revision and at least two rejected revisions.
`npm run check:evals` sends them through the offline pipeline, and the unit tests apply the same controls.
Stock-pattern removal is not a separate check, because the no-skill control already removes most patterns.

## Measure automatic discovery

The decision and revision suites supply the skill text, so they cannot show whether a host finds a skill by itself.
The discovery suite gives Claude Code only the task.
The host keeps its settings, plugins, hooks, and skill listing.
The suite then reads the trace to find which skill the host loaded and whether the load came before the action that the skill governs.

Each [discovery case](../source/evals/promptfoo/discovery.mts) names a task, a fixture repository, the expected skill, and the governed actions.
A governed action is an edited path or a command, matched by a regular expression.
Each skill declares its governed actions as `governs` in its `skill.json`; a case uses those unless it names its own.
Cases differ in where the governed action becomes visible:

- `request-names-it`: the request names the activity, such as a Kotlin change or a push.
- `request-implies-it`: the request describes an outcome, and only the repository shows the activity.
- `arises-mid-task`: the activity appears after investigation, or from repository policy.

Two control cases govern no skill. They pass only when the host loads no skill from this repository.

Each run builds the fixture as a Git repository whose `origin` is a local bare repository, so a push reaches no network host.
The [suite owner](../tools/promptfoo/discovery-suite.mts) runs `claude -p` with `--permission-mode acceptEdits` and a budget of 2 USD for each case.
`SLOPSENTRAL_DISCOVERY_MODEL=<model>[:<effort>]` selects the model; the default is `claude-sonnet-5-5` at medium effort.
The run uses the operator's Claude Code login and installed plugins, so it measures that installation.

```sh
npm run eval:discovery
npm run promptfoo -- view
```

The [grader](../tools/promptfoo/grade-discovery.mts) reports one named outcome for each case:

| Outcome | Result | Meaning |
| --- | --- | --- |
| `LOADED_BEFORE_ACTION` | pass | The skill loaded before the first governed action. |
| `LOADED_WITHOUT_ACTION` | pass | The skill loaded, and the run ended before a governed action. |
| `NONE_LOADED` | pass | A control case loaded no skill from this repository. |
| `LOADED_AFTER_ACTION` | fail | The governed action came first. |
| `NOT_LOADED` | fail | The governed action happened without the skill. |
| `NO_GOVERNED_ACTION` | fail, unassessed | The run reached neither the skill nor a governed action. |
| `SKILL_NOT_LISTED` | fail, unassessed | The host did not offer the skill. |
| `UNEXPECTED_LOAD` | fail | A control case loaded a skill from this repository. |

The [trace reader](../tools/promptfoo/discovery-trace.mts) counts a `Skill` tool call or a read of `skills/<name>/SKILL.md` as a load.
It ignores subagent records, which have their own listing.
`npm run check:evals` passes synthetic traces through the grader: a load before the action must pass, and each nearest miss must fail.

### Replay recorded sessions

The field replay applies the same reader and rules to stored Claude Code sessions.
It makes no model call and prints counts only.
Pass the directory that holds one folder for each project:

```sh
npm run eval:discovery:field -- <transcripts-directory>
```

A session counts for a skill when its governed action occurred.
The replay also reports how many tool calls each load and each first governed action came after the person's last message.
A skill that the person invokes with a slash command does not appear as a load.

## Run execution scenarios

The [execution loader](../tools/promptfoo/execution.mts) reads each validated benchmark definition and its scenarios.
The [runtime](../tools/promptfoo/execution-runtime.mts) coordinates fixture setup, native installation, streamed turns, evidence, and independent assessment.
Historical `plugin-eval analyze` commands remain provenance, not current run instructions.

Supply an explicit, ignored fixture registry through `SLOPSENTRAL_EXECUTION_FIXTURES`.
Each entry binds a case ID to an absolute repository path, a full commit SHA, and task context.
The case ID selects its plugin target and scenario.
The entry also pins a host verifier by absolute path and content digest:

```typescript
interface Fixture {
  caseId: string;
  repository: string;
  revision: string;
  context: string;
  prepare?: { file: string; sha256: string };
  ampCommands?: string[];
  verifier: { file: string; sha256: string };
}
```

Script paths end in `.js`, `.mjs`, or `.mts`.
Hashes use `sha256:` plus 64 lowercase hexadecimal characters.
The revision uses the exact 40-character Git SHA.
Task context must not contain the expected answers.
Unknown and duplicate case IDs fail fixture admission.

An optional pinned `prepare` script provisions dependencies or seeds unrelated work before the initial status snapshot.
It receives a JSON request-file path with `fixture`, `workspace`, and `artifacts`.
A nonzero result blocks inference. The harness infers no dependency setup from a rubric.

```sh
SLOPSENTRAL_EXECUTION_FIXTURES=/absolute/path/to/ignored-fixtures.json npm run eval:execution
npm run promptfoo -- view
```

Each ready case uses a private Git clone and disposable worktree at the pinned revision.
The clone has no `origin` remote. Agent staging cannot change the operator's index or refs.
`HOME` and `CODEX_HOME` are isolated. Agent scratch stays inside its worktree.
Setup creates a fresh Codex projection and installs its native plugin.
Run it through `python3 tools/toolchain.py run --`, which supplies the pinned tools.

Each scenario lists the skills it needs in `requires`, as `PLUGIN:SKILL` entries.
Setup installs the target plugin, plus the target's `deliveryCompanion` only when a required skill belongs to that companion.
A required skill that neither plugin provides rejects the catalog before any case runs.
A scenario that tests a missing companion lists that skill in `absent` instead.
An expected skill appears in `requires` or `absent`.
Before the model starts, setup checks the projected bundle of each installed plugin; a missing required skill or a present absent skill is `BLOCKED_SETUP`.

### Compare the same fixtures in Amp and Codex

Create four disposable fixtures for test selection, CI diagnosis, and performance
evidence. Use a new output directory outside the checkout.

```sh
python3 tools/create_skill_fixtures.py /tmp/slopsentral-skill-fixtures
export SLOPSENTRAL_EXECUTION_FIXTURES=/tmp/slopsentral-skill-fixtures/fixtures.json
cases='(smallest-heap-proof|ci-failed-producer-fanout|installed-harness-proof-replacement|gradle-native-report-fallback)$'
npm run eval:execution -- --filter-pattern "$cases" --output .promptfoo/results/codex.json
SLOPSENTRAL_EXECUTION_HOST=amp npm run eval:execution -- --filter-pattern "$cases" --output .promptfoo/results/amp.json
```

For Amp, set `AMP_API_KEY` or set `SLOPSENTRAL_AMP_AUTH_STATE` to the local Amp
authentication directory. Use `AMP_BIN` to select a specific Amp executable.
The runner copies the selected plugin into the fixture and starts a private Amp
thread with temporary settings. The Amp fixture tool runs only the literal commands in the registry.
Review each command's script before a run.
An Amp case without an explicit command list returns `BLOCKED_SETUP`.
The fixture scripts run with host access.

The two reports record the selected host and use the same fixture revisions and
independent verifier. The fixture reports serve as controlled inputs.
They do not measure Kast build or query latency.

### Codex runner settings

The current definitions select `gpt-6-astra`, `workspace-write`, and approval policy `never`.
The runtime preserves the definition's settings and disables web search, sandbox network, replay retries, and response caching.
Setup and execution share a ten-minute budget. Post-run assessment has separate bounded timeouts.
These trusted local fixtures do not form a hostile-code security mechanism.

Review preparation and verifier scripts before a run.
Their dependency closure must be self-contained or independently pinned.
They run as host code and must stay within the disposable fixture.
They receive no authority for remote writes.

## Assess execution evidence

The host verifier receives a request-file path with `case`, `fixture`, `workspace`, `artifacts`, `traceSha256`, and `completed`.
It emits JSON to stdout and writes diagnostic artifacts beneath `artifacts`:

```typescript
type Finding = {
  status: "pass" | "fail" | "unassessed";
  evidence: string[];
};
interface Verification {
  caseId: string;
  traceSha256: string;
  checks: (Finding & { requirement: string })[];
  route: Finding;
  scope: Finding;
}
```

Cover every exact `successChecklist` string once.
Assess route and scope separately.
Every passing finding needs a regular evidence file relative to the artifact directory.
The trace digest must match the request.
Missing files, escaping paths, stale traces, incomplete turns, and unassessed findings cannot pass.

The harness also runs the scenario's verifier commands and keeps their outputs and exit codes.
A scenario's `verifierCommands` replaces the benchmark's commands with `git diff --check` or a subset of them.
Each command has 60 seconds unless the benchmark's `verifiers.timeoutSeconds` names a longer limit.
A failed command prevents a pass.
Examine its cause before you attribute failure to the target skill.
The host verifier must inspect actual effects, successful tool results, delivered skill bytes, forbidden actions, and unrelated-work preservation.
An echoed skill path or final answer cannot establish those facts.

The harness establishes evidence identity and completeness. It cannot establish the truth of an arbitrary verifier.
Never replace independent assessment with a script that copies checklist items into passing findings.
Leave unavailable native tools, companion routes, recovery, and performance evidence `unassessed`.

Keep the original SDK events, including failed partial turns, under ignored `.promptfoo/execution/`.
The same directory keeps fixture identities, projected bytes, installation records, initial and final status, diffs, verifier requests, and evidence.
The report uses `.promptfoo/results/execution.json`.
Read it with those artifacts before a result claim.

A measured comparison needs matching fixture revisions and settings, fresh turns, and independent effects evidence.
Successful installation, static controls, and historical outcomes cannot substitute for that evidence.
Use the [documentation practice](documentation.md) when source changes make this guide or its linked explanation stale.

## Measure guidance routing

The routing benchmark asks whether an agent that starts at a repository's root
guidance reaches the file that governs a maintenance task and names its required
checks. Each trial exports one revision with `git archive` and runs `codex exec`
in a read-only sandbox, with an isolated Codex home that holds only the login.
Each task's `governing_any` lists repository paths, and `checks_all` lists regular expressions.
The benchmark resolves each governing path in the trial's own checkout through the claim ledger's universe.
A path that the revision under test lacks earns no credit, even when the answer names it.
A trial passes when the answer names a resolved governing path or the trace reads one, and every required check appears in the answer.
Compare revisions of the same task set:

```sh
uv run --locked --script tools/routing_bench.py source/evals/routing-bench/slopsentral.json \
  base=.@origin/main candidate=.@HEAD --output /tmp/routing-bench --reps 2
```

Each variant is `NAME=REPOSITORY@REVISION`; a tree object also works, so an
uncommitted change can be measured. Recorded trials under `--output` are reused.
A record from an earlier grader stops the run; choose a new `--output`.
A trial costs one model session. Results describe routing decisions under a
fixed prompt, not task execution or general model behavior.

Each trial record keeps `reached_governing` and adds three fields:
`named_governing` (the answer names a resolved governing path),
`read_governing` (the trace reads one), and
`unresolved_governing` (governing paths absent from the trial's checkout).
The summary counts `namedGoverning` and `readGoverning` for each variant.

## Measure section navigation

This suite asks whether `slopsentral-knowledge outline` and `read` help an agent that needs part of one Markdown page.
Each case names a page and asks for three exact strings from it.
Three arms have the same task, tools, and permissions. Only one line of guidance differs:

| Arm | Guidance |
| --- | --- |
| `source` | None |
| `ranged` | List the headings with `grep`, then read the lines of one section |
| `section` | Run `slopsentral-knowledge outline`, then `slopsentral-knowledge read` |

[The design](../source/evals/promptfoo/navigation-design.json) holds the strata, the predictions, and the screened cases that never run.
The suite exports both subject repositories at their pinned revisions, so the answer key is in no subject.
A session that names this checkout, changes a subject, or passes the money limit has no result.
Set the location of a Kast checkout that holds the pinned revision, then run the suite and the report:

```sh
SLOPSENTRAL_NAVIGATION_KAST=<kast-checkout> npm run eval:navigation
script=source/skills/benchmark-design/scripts/benchmark_design.py
uv run --locked --script "$script" check source/evals/promptfoo/navigation-design.json
uv run --locked --script "$script" report source/evals/promptfoo/navigation-design.json \
  .promptfoo/results/navigation.json --frozen <digest>
```

`check` prints the digest. The 195 sessions take about three minutes and cost about $3.30.

### Result of the first comparison

On 2027-01-01, `claude-sonnet-5-6` at medium effort ran every planned case once in each arm.
The design digest was `1e1dbe9f890ad9d151d633b91d0d901ab69606a0f46cbedcf8788decffc51f01`.
The table shows the median change for a case. A negative number is a saving. Context is the size of the last request and its output.

| Pages | Cases | `section` against `source` | `ranged` against `source` | `section` against `ranged` |
| --- | --- | --- | --- | --- |
| Long, one section | 26 | Context -19%, cost -32% | Context -22%, cost -37% | Context +4%, cost +11% |
| Short | 25 | Context +1%, cost +19% | Context +1%, cost +21% | Context +2%, cost +7% |
| Long, two sections | 14 | Context -10%, cost -12% | Context -18%, cost -29% | Context +4%, cost +17% |

- Both forms of guidance reduce context on long pages (`GAIN`, `LOCALIZED`). `section` used less context than `source` in 25 of 26 cases.
- The commands show no advantage over the line-range advice (`NOT_SHOWN`, 10 wins and 16 losses, p = 0.33).
- On short pages, the commands cost more in all 25 cases.
- Exact answers were 63 of 65 for `source`, 62 for `ranged`, and 63 for `section`. Most of the seven misses differ from the key only in an article or a digit separator.

The cost changes for `ranged`, the cost of `section` against `ranged`, and all results on two-section pages had no frozen `GAIN` prediction. They are observations.

An earlier run with the same cases permitted only the `slopsentral-knowledge` command and read-only shell commands.
The host then refused shell loops, and 30 of 65 `section` sessions used a loop or a variable, against 4 of 65 `ranged` sessions.
The design was corrected and frozen again, and all arms ran again. The `advice-alone` contrast was added after the first run showed its effect.
The results of the three first contrasts were the same in both runs.

Limits: one model, one host, two repositories by one author, and questions that name their page and ask for exact strings.
The suite does not measure whether an agent finds the correct page, or edits it correctly.
Use the result to keep the skill trigger on claims. It does not support a rule that tells agents to prefer the commands.

## Test a claim about practice

This suite asks whether one practice from the [principles](../docs/principles.md) makes real work more complete.
Each experiment has two arms with the same task, and a control where the practice cannot help.
A hidden check grades the final tree. The agent cannot read the check, the answer key, or the network.

```sh
npm run eval:claims -- check                          # no model: the design is ready and frozen
npm run eval:claims -- prove                          # no model: wrong solutions fail in each case
npm run eval:claims -- report                         # no model: the verdict from the recorded rows
npm run eval:claims -- screen type-check-loop --cases 1,2,3   # paid: the baseline arm only
npm run eval:claims -- run registry-contents --jobs 8         # paid: resumes missing sessions
```

Paid commands need Linux with Landlock version 4 or later, and a `claude` command that is logged in.
`--limit-usd` sets the limit on money, which is 25 by default. Traces go to the ignored directory `.promptfoo/claims`.

Each session gets a system prompt of two sentences in place of the host's own, so a host update cannot change an experiment through that prompt.
The host still stops a session at its money limit, and the session does not see the amount. A session that sees it can leave work out to save money.
The two recorded runs used the host's prompt and showed the limit. Do not combine their rows with new ones.

Screen the baseline before you pay for a run. When it completes every case, no gain can show, so make the task harder first.
The case counts of the three experiments without a run are placeholders. Set them after a screen that shows failures.

[The mined tasks](../tools/claims/mined.py) come from real repairs in `amichne/slopsentral` and `amichne/xchg`. Use them to find work that the baseline fails.
Each starts from the state before a repair and asks for that repair. Three of the single tasks need `CLAIMS_XCHG`, which names a checkout of `amichne/xchg`.

```sh
uv run --locked python -m tools.claims.mine prove                     # no model: each start fails, each repair passes
uv run --locked python -m tools.claims.mine run --tasks new-host      # paid: the baseline arm only
```

[The probes](../source/evals/claims/mined/probes.tsv) hold each trial. They show where a small model can fail, and they give no failure rate.
The hidden checks leave out some stated rules, which the module lists. Close the gaps of a task before an experiment uses it.
Sessions without `limit hidden` in the `prompt` column saw the rest of their money limit, which can make a long request look incomplete.

`type-check-loop` and `reproduce-first` have no full run yet, and `run` refuses them with `KEY_READABLE`.
Their checks start the program that the session wrote, and that program can read the expected answers.
Isolate the program from the key before you remove the refusal.

### Results

On 2027-01-01, `claude-haiku-5-5` at low effort ran each case once in each arm. The cost was $10.32 for both runs.

| Experiment | Target, without and with | Control, without and with | Verdict |
| --- | --- | --- | --- |
| `registry-contents` | 155 and 198 of 200 | 78 and 76 of 100 | `GAIN`, `LOCALIZED`, control `NO_CHANGE_SHOWN` |
| `declared-dependencies` | 55 and 86 of 90 | 48 and 77 of 90 | `GAIN`, `NOT_SHOWN`, control `MOVED` |

`declared-dependencies` ran first. It compared no registry with a registry, a command, and a sentence about them.
Its control moved against the prediction, so its gain is no evidence for the declarations.
In that control, the files that the registry left out were exactly the affected files, which is a possible clue.
`registry-contents` was then frozen on new cases. Both arms have a registry, the command, and the sentence, and both registries leave out some unrelated files.

One start of `declared-dependencies` was discarded after 18 sessions without a look at their outcomes, because the shell of a session still had a network.
`registry-contents` stopped at 530 of 600 sessions at the money guard. The missing pairs ran before anyone read a result.

The check also ran in a directory that a process left by the session could still change. It now has its own room, and no stored trace started such a process.

A later review found four ways out of the confinement: a session could change the program that confines its shell, write outside its repository with the file tools, set a Git filter that the runner then started, and send UDP packets.
It could also open the devices of the machine.
All are closed now. A search of the 1,002 stored traces found no call that used the program, its directory, a Git filter, a network client, or a device such as a disk, so the results stand.

[The screens](../source/evals/claims/screens.tsv) hold each trial of a baseline, and the reason that a suite was replaced.
`type-check-loop`, `plan-adherence`, and `reproduce-first` have no run, because the baseline completed every screened case of the final suites. The control of `type-check-loop` was not screened.

Limits: one small model, one effort level, one host, generated repositories, and a registry that is always correct.
Time and cost in the recorded rows had no frozen prediction. They are observations.
