import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { copyFile, mkdtemp, readFile, realpath, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import test from "node:test";
import { digest, gradeExecution, loadExecutionCases, loadFixtures } from "../promptfoo/execution.mts";
import { createExecutionConfig, preflight, retainEvidence } from "../promptfoo/execution-runtime.mts";
import { checkInstallation, checkSkillDiscovery } from "../promptfoo/qualification.mts";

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
  assert.equal(cases.length, 49);
  assert.equal(new Set(cases.map((item) => item.id)).size, 49);
  for (const item of cases) {
    const source = JSON.parse(await readFile(item.path, "utf8"));
    assert.deepEqual(item.scenario, source.scenarios.find((scenario) => scenario.id === item.scenario.id));
    assert.equal(item.sha256, digest(await readFile(item.path)));
    assert.equal(item.benchmark.runner.model, "gpt-6-astra");
    assert.equal(item.benchmark.runner.sandbox, "workspace-write");
    assert.equal(item.benchmark.runner.approvalPolicy, "never");
  }
});

test("qualification requires a unique enabled install and fresh discovery from the expected root", () => {
  const plugin = { name: "software-engineering", marketplaceName: "slopsentral", installed: true, enabled: true, version: "4.0.29" };
  const check = installed => checkInstallation({ installed }, plugin.name, plugin.version);
  assert.doesNotThrow(() => check([plugin]));
  for (const rows of [undefined, [], [plugin, plugin], ...[
    { installed: false }, { enabled: false }, { marketplaceName: "other" }, { version: "4.0.28" },
  ].map(change => [{ ...plugin, ...change }])]) assert.throws(() => check(rows));
  const root = "/cache/4.0.29/skills";
  const entry = "- software-engineering:tdd: Test (file: r1/tdd/SKILL.md)";
  const probe = (path, line = entry, role = "developer") => checkSkillDiscovery([
    { type: "message", role, content: [{ type: "input_text", text:
      "<skills_instructions>\n- `r1` = `" + path + "`\n### Available skills\n" + line + "\n</skills_instructions>" }] },
  ], plugin.name, "tdd", root);
  assert.doesNotThrow(() => probe(root));
  assert.throws(() => probe("/cache/4.0.28/skills"));
  assert.throws(() => probe(root, entry, "user"));
  assert.throws(() => probe(root, entry.replace("r1/", "r2/")));
  assert.throws(() => probe(root, entry.replace(":tdd:", ":tdd-extra:")));
  assert.throws(() => probe(root, ""));
});

test("preflight rejects missing inputs and blocks a mismatched verifier before inference", async t => {
  const directory = await mkdtemp(join(tmpdir(), "preflight-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const path = join(directory, "fixtures.json");
  await assert.rejects(preflight(undefined, "codex", []), /fixture/i);
  await writeFile(path, "[]");
  await assert.rejects(preflight(path, "codex", []), /fixture/i);
  const fixture = {
    caseId: item.id, repository: directory, revision: "a".repeat(40), context: "",
    verifier: { file: import.meta.filename, sha256: digest("wrong") },
  };
  await writeFile(path, JSON.stringify([fixture]));
  const [blocked] = await preflight(path, "codex", [item.id]);
  t.after(() => rm(blocked.artifacts, { recursive: true, force: true }));
  assert.equal(blocked.status, "BLOCKED_SETUP");
  assert.match(blocked.reason, /verifier digest mismatch/u);
  assert.equal("grade" in blocked, false);
  const { providers } = await createExecutionConfig(path);
  const result = await providers[0].callApi("", { vars: { caseId: item.id } });
  t.after(() => rm(result.metadata.artifacts, { recursive: true, force: true }));
  assert.equal(result.metadata.evidenceKind, "blocked-execution");
  assert.match(result.output, /^BLOCKED_SETUP:/u);
});

test("the generated setup probe rejects unavailable commands without running task actions", async t => {
  const directory = await mkdtemp(join(tmpdir(), "fixture-probe-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const root = join(directory, "generated");
  execFileSync("python3", ["tools/create_skill_fixtures.py", root]);
  const fixtures = await loadFixtures(join(root, "fixtures.json"), cases);
  assert.equal(fixtures.length, 4);
  const request = join(directory, "request.json");
  for (const fixture of fixtures) {
    assert.equal(digest(await readFile(fixture.prepare.file)), fixture.prepare.sha256);
    await writeFile(request, JSON.stringify({ fixture }));
    const output = execFileSync(process.execPath, [fixture.prepare.file, request], { cwd: fixture.repository, encoding: "utf8" });
    assert.deepEqual(JSON.parse(output), { available: fixture.ampCommands });
  }
  const first = fixtures[0];
  const absent = "node ./checks.mjs unavailable";
  for (const fixture of [
    { ...first, ampCommands: first.ampCommands.slice(1) },
    { ...first, ampCommands: first.ampCommands.slice(1), context: first.context.replace(first.ampCommands[0] + "\n", "") },
    { ...first, ampCommands: [absent], context: "Available literal shell commands:\n" + absent },
    { ...first, prepare: { ...first.prepare, sha256: digest("stale") } },
  ]) {
    const registry = join(directory, "broken.json");
    await writeFile(registry, JSON.stringify([fixture]));
    const [result] = await preflight(registry, "codex", []);
    t.after(() => rm(result.artifacts, { recursive: true, force: true }));
    assert.equal(result.status, "BLOCKED_SETUP");
    assert.match(result.reason, /preparation/u);
    await assert.rejects(readFile(join(result.artifacts, "events.jsonl")), { code: "ENOENT" });
  }
  await writeFile(request, JSON.stringify({ fixture: first }));
  await writeFile(join(first.repository, "checks.mjs"), "console.log('[]');");
  assert.throws(() => execFileSync(process.execPath, [first.prepare.file, request], {
    cwd: first.repository, stdio: "pipe",
  }), /Missing command/u);
});

test("missing fixtures cannot pass through the real promptfoo pipeline", async () => {
  process.env.PROMPTFOO_DISABLE_TELEMETRY = "1";
  process.env.PROMPTFOO_DISABLE_UPDATE = "1";
  process.env.PROMPTFOO_CONFIG_DIR = ".promptfoo";
  const { evaluate } = await import("promptfoo");
  const config = await createExecutionConfig(undefined);
  assert.equal(config.providers[0].handlesOwnRetries, true);
  const record = await evaluate({ ...config, providers: config.providers[0], writeLatestResults: false }, {
    cache: false, maxConcurrency: 1, showProgressBar: false,
  });
  const summary = await record.toEvaluateSummary();
  assert.equal(summary.results.length, cases.length);
  assert.equal(summary.stats.successes, 0);
  assert.equal(summary.stats.failures, cases.length);
  assert.equal(summary.stats.errors, 0);
  for (const row of summary.results) {
    assert.match(row.gradingResult.reason, /^BLOCKED_SETUP:/u);
    assert.equal(row.response.metadata.evidenceKind, "blocked-execution");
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
  const result = await providers[0].callApi("", { vars: { caseId: item.id } });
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
  let tool;
  const { default: initialize } = await import(pathToFileURL(join(directory, "tool.mjs")));
  await initialize({ registerTool(definition) { tool = definition; } });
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
    assert.deepEqual(result.checks.map(check => check.status), ["pass", expected]);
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
