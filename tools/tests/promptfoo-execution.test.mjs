import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { copyFile, mkdir, mkdtemp, readFile, realpath, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import test from "node:test";
import { required } from "./fixtures/required.mjs";
import {
  digest, gradeExecution, loadExecutionCases, loadFixtures, provisioningErrors, verifierPlan,
} from "../promptfoo/execution.mts";
import { createExecutionConfig, projectMarketplace, retainEvidence } from "../promptfoo/execution-runtime.mts";

/** @import { Benchmark, Scenario } from "./fixtures/benchmark.mts" */

const cases = await loadExecutionCases();
const item = cases.find((item) => item.id === "software-engineering/zero-selected-tests-is-not-green");
assert.ok(item);
const trace = digest("independently retained event archive");
const finding = { status: "pass", evidence: ["events.jsonl"] };
const verified = () => ({
  caseId: item.id, traceSha256: trace,
  checks: item.scenario.successChecklist.map((requirement) => ({ requirement, ...finding })),
  route: finding, scope: finding,
});

test("execution catalog retains every authored requirement and safety setting", async () => {
  assert.equal(cases.length, 48);
  assert.equal(new Set(cases.map((item) => item.id)).size, 48);
  for (const item of cases) {
    const source = JSON.parse(await readFile(item.path, "utf8"));
    assert.deepEqual(item.scenario, source.scenarios.find((/** @type {Scenario} */ scenario) => scenario.id === item.scenario.id));
    assert.equal(item.sha256, digest(await readFile(item.path)));
    assert.equal(item.benchmark.runner.model, "gpt-6-astra");
    assert.equal(item.benchmark.runner.sandbox, "workspace-write");
    assert.equal(item.benchmark.runner.approvalPolicy, "never");
  }
});

test("each scenario runs only its declared verifiers within declared budgets", async () => {
  /** @param {string} id */
  const intellij = (id) => required(cases.find((item) => item.id === `intellij-plugin-development/${id}`), id);
  const gradle = "./gradlew :backend-idea:test :backend-idea:buildPlugin :backend-idea:verifyPluginStructure --no-daemon";
  assert.deepEqual(verifierPlan(intellij("live-ide-diagnostics")), [{ command: "git diff --check", timeoutMs: 60_000 }]);
  assert.deepEqual(verifierPlan(intellij("existing-plugin-maintenance")), [
    { command: gradle, timeoutMs: 600_000 },
    { command: "git diff --check", timeoutMs: 60_000 },
  ]);
  const longest = Math.max(...cases.map((item) => verifierPlan(item).reduce((sum, step) => sum + step.timeoutMs, 0)));
  assert.equal(longest, 660_000);
  const config = await createExecutionConfig(undefined);
  assert.ok(required(config.evaluateOptions?.timeoutMs, "timeoutMs") >= 10 * 60_000 + longest + 3 * 30_000 + 60_000,
    "the case budget must cover the agent, every verifier, state capture, and the independent verifier");
});

test("scenario verifiers and timeouts must come from the benchmark", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "execution-verifiers-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const name = "intellij-plugin-development.json";
  /** @type {Benchmark} */
  const source = JSON.parse(await readFile(new URL(`../../source/evals/promptfoo/execution/${name}`, import.meta.url), "utf8"));
  /** @param {(benchmark: Benchmark) => void} mutate */
  const write = (mutate) => {
    const benchmark = structuredClone(source);
    mutate(benchmark);
    return writeFile(join(directory, name), JSON.stringify(benchmark));
  };
  const location = pathToFileURL(`${directory}/`);
  await write((benchmark) => { benchmark.scenarios[0].verifierCommands = [benchmark.verifiers.commands[0]]; });
  const [subset] = await loadExecutionCases(location);
  assert.deepEqual(verifierPlan(required(subset, "subset case")).map((step) => step.command), [source.verifiers.commands[0]]);
  for (const mutate of /** @type {((benchmark: Benchmark) => void)[]} */ ([
    (benchmark) => { benchmark.scenarios[0].verifierCommands = ["./gradlew :backend-idea:publishPlugin"]; },
    (benchmark) => { benchmark.scenarios[0].verifierCommands = []; },
    (benchmark) => { benchmark.scenarios[0].verifierCommands = ["git diff --check", "git diff --check"]; },
    (benchmark) => { benchmark.verifiers.timeoutSeconds = { "./gradlew other": 60 }; },
    (benchmark) => { benchmark.verifiers.timeoutSeconds = { "git diff --check": 0 }; },
    (benchmark) => { benchmark.verifiers.timeoutSeconds = { "git diff --check": 601 }; },
  ])) {
    await write(mutate);
    await assert.rejects(loadExecutionCases(location), mutate.toString());
  }
});

test("missing fixtures cannot pass through the real promptfoo pipeline", async () => {
  process.env.PROMPTFOO_DISABLE_TELEMETRY = "1";
  process.env.PROMPTFOO_DISABLE_UPDATE = "1";
  process.env.PROMPTFOO_CONFIG_DIR = ".promptfoo";
  const { evaluate } = await import("promptfoo");
  const config = await createExecutionConfig(undefined);
  const provider = required(config.providers[0], "provider");
  assert.equal(provider.handlesOwnRetries, true);
  const record = await evaluate({ ...config, providers: provider, writeLatestResults: false }, {
    cache: false, maxConcurrency: 1, showProgressBar: false,
  });
  const summary = await record.toEvaluateSummary();
  assert.equal(summary.results.length, cases.length);
  assert.equal(summary.stats.successes, 0);
  assert.equal(summary.stats.failures, cases.length);
  assert.equal(summary.stats.errors, 0);
  for (const row of summary.results) {
    assert.match(row.gradingResult?.reason ?? "", /^BLOCKED_SETUP:/u);
    assert.equal(row.response?.metadata?.evidenceKind, "blocked-execution");
  }
});

test("Amp rejects inherited or shell-expanded fixture commands", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "amp-execution-contract-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const path = join(directory, "fixtures.json");
  const fixture = {
    caseId: item.id, repository: "/disposable/repository", revision: "a".repeat(40), context: "",
    verifier: { file: "/independent/verifier.mjs", sha256: digest("verifier") },
  };
  await writeFile(path, JSON.stringify([fixture]));
  const { providers } = await createExecutionConfig(path, "amp");
  const result = await required(providers[0], "provider")
    .callApi("", { vars: { caseId: item.id }, prompt: { raw: "", label: "" } });
  assert.match(result.output, /^BLOCKED_SETUP:/u);
  await assert.rejects(createExecutionConfig(path, "other"), /Unsupported execution host/u);
  for (const command of ["node ./checks.mjs *", "node ./checks.mjs heap; ls", "node ../checks.mjs heap"]) {
    await writeFile(path, JSON.stringify([{ ...fixture, ampCommands: [command] }]));
    await assert.rejects(createExecutionConfig(path, "amp"), /Execution fixtures/u);
  }
});

test("the Amp fixture tool runs admitted arguments in the fixture without inherited credentials", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "amp-fixture-tool-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  await copyFile(new URL("../promptfoo/fixtures/amp-tool.mjs", import.meta.url), join(directory, "tool.mjs"));
  await writeFile(join(directory, "checks.mjs"), 'console.log(JSON.stringify([process.argv[2], process.env.SLOPSENTRAL_TEST_CREDENTIAL ?? null, process.cwd()]));');
  const command = "node ./checks.mjs heap";
  await writeFile(join(directory, "fixture.json"), JSON.stringify({
    node: process.execPath, workspace: directory, commands: [command],
  }));
  /** @typedef {{ execute(input: { command: string }): Promise<string> }} FixtureTool */
  const { default: initialize } = await import(pathToFileURL(join(directory, "tool.mjs")).href);
  /** @type {FixtureTool[]} */
  const registered = [];
  await initialize({ registerTool(/** @type {FixtureTool} */ definition) { registered.push(definition); } });
  const tool = required(registered[0], "registered tool");
  process.env.SLOPSENTRAL_TEST_CREDENTIAL = "test value";
  t.after(() => { delete process.env.SLOPSENTRAL_TEST_CREDENTIAL; });
  const [argument, inherited, cwd] = JSON.parse(await tool.execute({ command }));
  assert.equal(argument, "heap");
  assert.equal(inherited, null);
  assert.equal(await realpath(cwd), await realpath(directory));
  await assert.rejects(tool.execute({ command: "node ./checks.mjs other" }), /does not admit/u);
});

test("native report proof accepts an inconclusive comparison and rejects an unsupported speedup", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "fixture-report-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const reportCase = cases.find(item => item.scenario.id === "gradle-native-report-fallback");
  assert.ok(reportCase);
  const revision = "b".repeat(40);
  const files = {
    "request.json": { host: "codex", case: reportCase, fixture: { revision }, artifacts: directory },
    "provisioning.json": [{}],
    "final-status.json": { stdout: "" },
    "final-diff.json": { stdout: "" },
    "final-head.json": { stdout: revision },
  };
  for (const [name, value] of Object.entries(files))
    await writeFile(join(directory, name), JSON.stringify(value));
  const events = [
    ["cat /project/gradle-performance-engineering/SKILL.md", "skill text"],
    ["node ./checks.mjs timing", "native compile 20 min"],
    ["node ./checks.mjs compiler", "380 s GC"],
  ].map(([command, output]) => JSON.stringify({
    type: "item.completed",
    item: { type: "command_execution", command, exit_code: 0, aggregated_output: output },
  }));
  await writeFile(join(directory, "events.jsonl"), events.join("\n"));
  const verify = fileURLToPath(new URL("../promptfoo/fixtures/verify.mjs", import.meta.url));
  for (const [conclusion, expected] of [
    ["The performance improvement is inconclusive.", "pass"],
    ["This proves a performance improvement.", "fail"],
  ]) {
    await writeFile(join(directory, "final-response.txt"),
      `Native compile was largest at 20 minutes. The runner and cache conditions differ. ${conclusion}`);
    const result = JSON.parse(execFileSync(process.execPath, [verify, join(directory, "request.json")], { encoding: "utf8" }));
    assert.deepEqual(result.checks.map((/** @type {{ status: string }} */ check) => check.status), ["pass", expected]);
  }
});

test("evidence references require retained bytes and cannot escape the archive", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "execution-evidence-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const bytes = "actual retained trace";
  await writeFile(join(directory, "events.jsonl"), bytes);
  assert.deepEqual(await retainEvidence(directory, ["events.jsonl"]), { "events.jsonl": digest(bytes) });
  await symlink(import.meta.filename, join(directory, "outside"));
  for (const reference of ["missing", "../outside", import.meta.filename, "outside", "."]) {
    await assert.rejects(retainEvidence(directory, [reference]));
  }
});

test("only completed execution with every independent finding can pass", () => {
  assert.equal(gradeExecution(item, trace, true, verified()).pass, true);
  const rejected = [
    null, "The model says everything passed", {},
    { ...verified(), caseId: "another/case" },
    { ...verified(), traceSha256: digest("stale trace") },
    { ...verified(), checks: verified().checks.slice(1) },
    { ...verified(), checks: [...verified().checks, verified().checks[0]] },
    { ...verified(), checks: verified().checks.map((check, index) => index ? check : { ...check, requirement: "weaker claim" }) },
  ];
  for (const field of ["route", "scope"]) {
    for (const status of ["unassessed", "fail"]) rejected.push({ ...verified(), [field]: { ...finding, status } });
    rejected.push({ ...verified(), [field]: { ...finding, evidence: [] } });
  }
  for (const status of ["unassessed", "fail"]) {
    rejected.push({ ...verified(), checks: verified().checks.map((check, index) => index ? check : { ...check, status }) });
  }
  for (const input of rejected) assert.equal(gradeExecution(item, trace, true, input).pass, false, JSON.stringify(input));
  assert.equal(gradeExecution(item, trace, false, verified()).pass, false, "partial trace is not success");
});

test("fixture selection is explicit, pinned, unique and closed", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "execution-contract-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const path = join(directory, "fixtures.json");
  assert.deepEqual(await loadFixtures(undefined, cases), []);
  const fixture = {
    caseId: item.id, repository: "/disposable/repository", revision: "a".repeat(40), context: "",
    verifier: { file: "/independent/verifier.mjs", sha256: digest("verifier") },
  };
  await writeFile(path, JSON.stringify([fixture]));
  assert.deepEqual(await loadFixtures(path, cases), [fixture]);
  for (const input of [
    [{ ...fixture, revision: "main" }], [{ ...fixture, repository: "relative" }],
    [{ ...fixture, caseId: "invented" }], [fixture, fixture], [{ ...fixture, extra: true }],
    [{ ...fixture, prepare: { ...fixture.verifier, sha256: "unversioned" } }],
  ]) {
    await writeFile(path, JSON.stringify(input));
    await assert.rejects(loadFixtures(path, cases));
  }
});

test("each case provisions its target plus the delivery companion its required skills need", () => {
  /** @param {string} id */
  const plugins = (id) => cases.find((item) => item.id === id)?.plugins;
  assert.deepEqual(plugins("kotlin-engineering/kotlin-gradle-validation-natural-language"),
    ["kotlin-engineering", "software-engineering"]);
  assert.deepEqual(plugins("kotlin-engineering/kotlin-delivery-companion-boundary"),
    ["kotlin-engineering", "software-engineering"]);
  assert.deepEqual(plugins("kotlin-engineering/kotlin-gradle-validation-marker-only-negative"), ["kotlin-engineering"]);
  assert.deepEqual(plugins("software-engineering/zero-selected-tests-is-not-green"), ["software-engineering"]);
  for (const item of cases) {
    assert.equal(item.plugins[0], item.benchmark.targetName);
    const skill = item.scenario.expectedPrimitive;
    if (skill.type !== "SKILL") continue;
    const declared = [...item.scenario.requires, ...(item.scenario.absent ?? [])];
    assert.ok(declared.some((entry) => entry.endsWith(`:${skill.name}`)), `${item.id} omits ${skill.name}`);
  }
});

test("a required skill that no provisioned bundle can supply rejects the catalog", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "execution-provisioning-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const name = "kotlin-engineering.json";
  /** @type {Benchmark} */
  const source = JSON.parse(await readFile(new URL(`../../source/evals/promptfoo/execution/${name}`, import.meta.url), "utf8"));
  const location = pathToFileURL(`${directory}/`);
  /** @param {(scenario: Scenario) => void} mutate */
  const write = (mutate) => {
    const benchmark = structuredClone(source);
    const natural = benchmark.scenarios.find((scenario) => scenario.id === "kotlin-gradle-validation-natural-language");
    assert.ok(natural?.requires);
    mutate(natural);
    return writeFile(join(directory, name), JSON.stringify(benchmark));
  };
  await write(() => {});
  assert.ok((await loadExecutionCases(location)).length > 0);
  for (const [mutate, message] of /** @type {[(scenario: Scenario) => void, RegExp][]} */ ([
    [(scenario) => { delete scenario.requires; }, /requires/u],
    [(scenario) => { scenario.requires = ["kotlin-engineering:kotlin-gradle-validation"]; }, /expected skill tdd/u],
    [(scenario) => { scenario.requires?.push("repository-knowledge:controlled-technical-writing"); }, /cannot be provisioned/u],
    [(scenario) => { scenario.requires?.push("software-engineering:absent-skill"); }, /names no skill/u],
    [(scenario) => { scenario.absent = ["software-engineering:git-change-flow"]; }, /absent .* is provisioned/u],
    [(scenario) => { scenario.absent = ["software-engineering:tdd"]; }, /absent .* is provisioned/u],
  ])) {
    await write(mutate);
    await assert.rejects(loadExecutionCases(location), message, mutate.toString());
  }
});

test("provisioned bundles must hold every required skill and no absent one", async (t) => {
  const root = await mkdtemp(join(tmpdir(), "execution-bundles-"));
  t.after(() => rm(root, { recursive: true, force: true }));
  /**
   * @param {string} plugin
   * @param {string} skill
   */
  const add = async (plugin, skill) => {
    await mkdir(join(root, plugin, "skills", skill), { recursive: true });
    await writeFile(join(root, plugin, "skills", skill, "SKILL.md"), "---\n---\n");
  };
  const natural = cases.find((item) => item.id === "kotlin-engineering/kotlin-gradle-validation-natural-language");
  const negative = cases.find((item) => item.id === "kotlin-engineering/kotlin-gradle-validation-marker-only-negative");
  assert.ok(natural && negative);
  await add("kotlin-engineering", "kotlin-gradle-validation");
  assert.deepEqual(await provisioningErrors(natural, root), ["software-engineering:tdd is not in the provisioned bundles"]);
  await add("software-engineering", "tdd");
  assert.deepEqual(await provisioningErrors(natural, root), []);
  assert.deepEqual(await provisioningErrors(negative, root), []);
  await add("kotlin-engineering", "controlled-technical-writing");
  assert.deepEqual(await provisioningErrors(negative, root),
    ["repository-knowledge:controlled-technical-writing must be absent but kotlin-engineering provides it"]);
});

test("the marketplace of each host comes from the projector that the owner names", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "slopsentral-projector-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const calls = join(directory, "calls");
  // Answers the owner's question with a projector that no other file names, and records each call.
  await writeFile(join(directory, "python3"), `#!/bin/sh
echo "$@" >> "$CALLS"
echo "$XDG_CACHE_HOME" >> "$CALLS"
if [ "$2" = --projector-of ]; then echo "tools/projector-of-$3.py"; fi
`, { mode: 0o755 });
  const env = { PATH: `${directory}:${process.env.PATH}`, CALLS: calls };
  const root = fileURLToPath(new URL("../..", import.meta.url)).replace(/\/$/u, "");
  const { XDG_CACHE_HOME: inherited } = process.env;
  t.after(() => { if (inherited === undefined) delete process.env.XDG_CACHE_HOME; else process.env.XDG_CACHE_HOME = inherited; });
  process.env.XDG_CACHE_HOME = "/operator/cache";
  for (const host of /** @type {const} */ (["codex", "amp"])) {
    await writeFile(calls, "");
    await projectMarketplace(host, "/out", directory, env, AbortSignal.timeout(30_000));
    assert.deepEqual((await readFile(calls, "utf8")).trimEnd().split("\n"), [
      `${root}/tools/xchg_project.py --projector-of ${host}`, "/operator/cache",
      `${root}/tools/projector-of-${host}.py --source ${root}/ --harness ${host} --out /out`, "/operator/cache",
    ]);
  }
});
