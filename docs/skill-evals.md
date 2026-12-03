# Skill evals

Use the decision suite for choices under supplied instructions.
Use the execution suite for tool-backed tasks with pinned fixtures and independent host evidence.
Keep both results separate from offline controls and historical routing records.
Use the [session audit tool](session-audit.md) to examine Pi, Claude Code, and Codex history.

| Evidence surface | Source owner | Entry point | Evidence limit |
| --- | --- | --- | --- |
| Decision cases | `source/evals/promptfoo/cases.mts` | `npm run eval:skills` | Supplied instructions and choices, without tools or automatic routing |
| Writing revisions | `source/evals/promptfoo/revisions.mts` | `npm run eval:revisions` | Supplied writing skill against a no-skill control, graded by fixed lexical checks |
| Offline controls | `tools/promptfoo/smoke.ts` and unit tests | `npm run check:evals` | Synthetic answers exercise the grader and pipeline |
| Execution setup | `tools/promptfoo/execution-runtime.mts` | `npm run eval:preflight` | Fixture and native setup without a task turn or score |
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
npm run eval:skills -- --filter-pattern ': field-'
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

## Add a decision regression

Use [Promptfoo Eval Construction](../source/skills/promptfoo-eval-construction/SKILL.md) to turn review examples into cases in the same pull request.
Match each example to a case in `source/evals/promptfoo/cases.mts`, or add the missing decision.
Use a stable ID for a concrete failure pattern.
When the case changes meaning, change its ID.
Keep the expected answer and rationale outside the rendered prompt.
Include a legal choice and its nearest plausible error.
Distribute correct choices across positions.

Use `decisionPair` when changing one fact should change the answer.
The pair shares a scenario, choices, skill, and references. Each variant adds one fact and its own answer and rationale.
For example, `field-route-optional` and `field-route-required` use the same traces but change which tasks require the skill.
The report links partners through `pairedCaseId`. The offline check rejects each partner's answer on the other case.
Compare both variants under each prompt. A model that always makes the same choice can pass one side by chance.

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
It receives a JSON request-file path with `host`, `fixture`, `workspace`, and `artifacts`.
A nonzero result blocks inference. The harness infers no dependency setup from a rubric.

### Check setup without a model turn

Review the registry and preparation code first. Preflight runs that code and
installs into disposable state. It shares the execution setup path. Run it
for all registered cases or supply exact case IDs after `--`.

```sh
export SLOPSENTRAL_EXECUTION_FIXTURES=/absolute/path/to/ignored-fixtures.json
npm run --silent eval:preflight -- software-engineering/smallest-heap-proof
```

The JSON report gives each selected case a status, reason and evidence directory
when available. Missing or empty registries, unknown selections and failed setup
return exit 2. Keep `BLOCKED_SETUP` separate from model failures.
Inspect `preflight.json` and the named stage before retrying.

For Codex, the runner verifies a single enabled plugin at the projected version.
For a skill case it also compares the installed `SKILL.md` digest and checks the
entry and cache root in a fresh `codex debug prompt-input` from the fixture.
The runner retains the entry and hashes in `discovery.json`. It attaches the
operator's Codex login only for execution. Amp uses its authenticated
`skill info` command. A `READY` result covers these setup checks only.
Model access, tool selection and task effects still need a real turn.
Execution repeats setup in a fresh workspace and never consumes an old pass.

```sh
npm run eval:execution -- --filter-pattern 'smallest-heap-proof$'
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
npm run --silent eval:preflight
cases='(smallest-heap-proof|ci-failed-producer-fanout|installed-harness-proof-replacement|gradle-native-report-fallback)$'
npm run eval:execution -- --filter-pattern "$cases" --output .promptfoo/results/codex.json
SLOPSENTRAL_EXECUTION_HOST=amp npm run eval:execution -- --filter-pattern "$cases" --output .promptfoo/results/amp.json
```

The four generated fixtures pin a preparation script that checks the advertised
commands against the allowlist and the fixture's command table. It reads the
table without running the benchmark actions. Regenerate older fixtures in a
new directory to include this check.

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
