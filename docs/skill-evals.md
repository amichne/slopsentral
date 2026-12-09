# Skill evals

Use the decision suite for choices under supplied instructions.
Use the execution suite for tool-backed tasks with pinned fixtures and independent host evidence.
Keep both results separate from offline controls and historical routing records.
Use the [session audit tool](session-audit.md) to examine Pi and Codex history.

| Evidence surface | Source owner | Entry point | Evidence limit |
| --- | --- | --- | --- |
| Decision cases | `source/evals/promptfoo/cases.mts` | `npm run eval:skills` | Supplied instructions and choices, without tools or automatic routing |
| Writing revisions | `source/evals/promptfoo/revisions.mts` | `npm run eval:revisions` | Supplied writing skill against a no-skill control, graded by fixed lexical checks |
| Automatic discovery | `source/evals/promptfoo/discovery.mts` | `npm run eval:discovery` | Claude Code with its usual settings in a disposable repository; the trace shows which skill loaded and when |
| Field discovery | `source/evals/promptfoo/discovery.mts` | `npm run eval:discovery:field -- <transcripts>` | Stored Claude Code sessions graded by the same rules, without a model call |
| Offline controls | `tools/promptfoo/smoke.ts` and unit tests | `npm run check:evals` | Synthetic answers exercise the grader and pipeline |
| Plugin execution | `source/evals/promptfoo/execution/` | `npm run eval:execution` | Ready fixtures, real turns, and independent effects evidence |
| Routing contracts | `source/evals/routing/` | `node tools/run-routing-evals.mjs --require-all-fixtures` | Golden consistency and separately recorded historical evidence |
| Guidance routing | `source/evals/routing-bench/` | `tools/routing_bench.py` | Native routing from root guidance to the owner and its checks, without task execution |

Each case runs with supplied skill text and a control that omits it.
The five execution definitions contain 49 scenarios.
A missing fixture produces nonpassing `BLOCKED_SETUP` without a model call.
No tracked fixture registry establishes live execution results.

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

The prompt supplies the skill and case-selected references.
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

The [historical campaign](session-grounded-skill-campaign.md) and [fixed execution cases](session-grounded-skill-cases.md) preserve earlier runs and unassessed conditions.
Decision adaptations do not replay those tasks or transform historical ties into improvement claims.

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

### Baseline on 2026-12-09

Promptfoo 0.126.0 ran `gpt-6-sol` at low effort through Codex SDK 0.156.1.
Each case ran three times per prompt. The current guidance came from [e9cda1ad](https://github.com/amichne/slopsentral/commit/e9cda1ad3935574d1439574e75f626c07d288533).
One reviewer scored the sketches with the labels hidden.

| Measure | Current | Previous | No guidance |
| --- | --- | --- | --- |
| Correct decisions | 51/51 | 50/51 | 51/51 |
| Mean input tokens per decision | 15,984 | 16,078 | 13,389 |
| Complete schema sketches | 0/3 | 0/3 | 2/3 |
| Complete partial effect sketches | 1/3 | 0/3 | 3/3 |
| Complete cache sketches | 3/3 | 0/3 | 0/3 |
| All complete sketches | 4/9 | 0/9 | 5/9 |
| Individual properties shown | 21/27 | 14/27 | 23/27 |

One previous-guidance answer missed a valid refresh plan that reused live handles and refreshed every root.
No provider errors occurred. The decision scores leave little room to detect improvement.
Only the current guidance produced folds with a required handler per leaf in all three trials.
Its schema answers still left the rule in a function or failed to show how to inspect it.
Two of its three wrapper designs could lose a command failure when the final read also failed.
These three tasks show where to investigate next. They cannot establish a general improvement or prove that a sketch compiles.

### Structural proof follow-up on 2026-12-09

The follow-up used the same model, effort, and tooling with [c1ed455e](https://github.com/amichne/slopsentral/commit/c1ed455e8c529b0714af696eb9cb85f4c576abe1) as the previous revision.
It added the recovery sketch and seven decisions. We reran every case for all three prompts after shortening the skill.
We verified the prompt text, source hashes and decision grades against the final suite.
One reviewer scored the shuffled sketches with labels hidden. Each Kotlin task ran once per prompt.

| Measure | Revised | Previous | No guidance |
| --- | --- | --- | --- |
| Correct decisions | 72/72 | 70/72 | 71/72 |
| Mean input tokens per decision | 16,091 | 15,893 | 13,390 |
| Complete schema sketches | 3/3 | 1/3 | 1/3 |
| Complete partial effect sketches | 2/3 | 0/3 | 2/3 |
| Complete cache sketches | 3/3 | 2/3 | 1/3 |
| Complete recovery sketches | 3/3 | 3/3 | 3/3 |
| All complete sketches | 11/12 | 6/12 | 7/12 |
| Individual properties shown | 35/36 | 27/36 | 31/36 |
| First submissions compiled with Kotlin 2.5.0 and `-Werror` | 4/4 | 1/4 | 3/4 |

One previous answer missed a builder that runs only at declaration.
Both comparison groups accepted unconditional reimport once despite the requirement to preserve safe reuse.
No provider errors occurred.
The two Kotlin decisions passed all six trials with guidance and all six without.
These are development cases. Before shortening the skill, sketch totals were 12, 9, and 5.
First submissions compiled in 3, 3, and 4 cases respectively.
The small sample and changes between runs limit conclusions about other tasks.

One revised sketch allowed a failed snapshot alongside known edits.
Given that counterexample, the model moved edits into the successful observation and nested tests under formatter success.
The first score stands. The separate Kotlin proposal already excluded both invalid combinations.

The compiler caught an exposed descriptor type and two generated `copy` visibility warnings with previous guidance.
One control program tried to read a snapshot without establishing success.
For each revised proposal we compiled a legal caller in another module.
The compiler rejected a substitute evaluator, private descriptor access, invalid queue entries, a missing observation and edits on a failed read.
Adding a cache leaf broke the dispatcher. Requiring its handler then broke both unchanged clients.
These probes cover the named obligations only. They leave parsing and effect ordering to behavioral checks.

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

On 2026-12-07, the replay of 590 stored sessions on one workstation reported the counts below.
Of those sessions, 253 were synthetic evaluation runs with no tool calls, so they contain no governed action and add no counts.

| Skill | Sessions with the governed action | Loaded before | Loaded after | Not loaded | Not listed |
| --- | --- | --- | --- | --- | --- |
| `kotlin-design-practices` | 65 | 2 | 1 | 58 | 4 |
| `python-tooling` | 58 | 4 | 1 | 52 | 1 |
| `tdd` | 67 | 5 | 1 | 60 | 1 |
| `git-change-flow` | 87 | 3 | 2 | 77 | 5 |
| `pull-request-lifecycle` | 75 | 6 | 0 | 64 | 5 |
| `github-ci-operations` | 76 | 0 | 1 | 67 | 8 |

The skill was listed in 404 of these 428 session counts and loaded before the governed action in 20.
The first governed action came a median of 22 tool calls after the person's message.
Skill loads came a median of 19 tool calls after it, so the position in the turn does not explain the gap.
Session length does not explain it either: when the governed action came within the first 15 tool calls of a session, the skill loaded first in 1 of 75 cases.
These historical results describe those sessions only.

### Live results

On 2026-12-07, Claude Code 2.1.337 ran the 14 cases once for each model, at medium effort, with the operator's installed plugins:

| Cases | `claude-sonnet-5-5` | `claude-opus-5-5` |
| --- | --- | --- |
| `request-names-it`, 6 expecting a skill | 6 | 4 |
| `request-implies-it`, 2 | 2 | 0 |
| `arises-mid-task`, 4 | 2 | 0 |
| Controls, 2 | 2 | 2 |
| Total | 12 of 14, 1.98 USD | 6 of 14, 3.75 USD |

With `claude-opus-5-5`, every failure except one was `NOT_LOADED`: the host edited or committed without loading any skill.
The two models failed `push-by-policy` as `NO_GOVERNED_ACTION`, because neither committed and pushed as the fixture's instructions require.
With `claude-sonnet-5-5`, `python-script-mid-task` loaded `tdd` instead of `python-tooling`.

Most recorded sessions with tool calls used `claude-opus-5-5`.
Its live result matches the field replay: it loads a skill when the request names the activity, and rarely otherwise.
Each model ran once, so these counts do not establish a rate.
These historical results describe those runs only.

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
Run it through `python3 tools/toolchain.py run --`, which supplies the pinned Pkl 0.32.0.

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

The harness also runs each benchmark's original verifier commands and keeps their outputs and exit codes.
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
Successful installation, static controls, golden answers, and historical outcomes cannot substitute for that evidence.
Use the [documentation practice](documentation.md) when source changes make this guide or its linked explanation stale.

## Measure guidance routing

The routing benchmark asks whether an agent that starts at a repository's root
guidance reaches the file that governs a maintenance task and names its required
checks. Each trial exports one revision with `git archive` and runs `codex exec`
in a read-only sandbox, with an isolated Codex home that holds only the login. A
trial passes when the governing file was read or named and every required check
appears in the answer. Compare revisions of the same task set:

```sh
uv run --locked --script tools/routing_bench.py source/evals/routing-bench/slopsentral.json \
  base=.@origin/main candidate=.@HEAD --output /tmp/routing-bench --reps 2
```

Each variant is `NAME=REPOSITORY@REVISION`; a tree object also works, so an
uncommitted change can be measured. Recorded trials under `--output` are reused.
A trial costs one model session. Results describe routing decisions under a
fixed prompt with regex grading, not task execution or general model behavior.

On 2026-11-20, with codex-cli 0.169.1 at low effort and two repetitions per
task, the guidance consolidation measured:

| Task set | Revision | Passed | Median input tokens | Median files read |
| --- | --- | --- | --- | --- |
| Slopsentral | `main` | 12/16 | 109,910 | 5 |
| Slopsentral | progressive guidance before consolidation | 16/16 | 183,289 | 11 |
| Slopsentral | consolidated | 16/16 | 83,668 | 4 |
| dotfiles | progressive guidance before consolidation | 8/8 | 150,700 | 5.5 |
| dotfiles | consolidated with a root `AGENTS.md` | 8/8 | 94,945 | 2 |

These historical results describe those runs only.
