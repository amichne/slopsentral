import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";

const repoRoot = path.resolve(import.meta.dirname, "../..");

/** @import { Benchmark, Scenario } from "./fixtures/benchmark.mts" */

/** @param {string} relativePath */
function readJson(relativePath) {
  return JSON.parse(fs.readFileSync(path.join(repoRoot, relativePath), "utf8"));
}

test("every plugin publishes one safe benchmark definition", () => {
  const schema = readJson("source/schemas/evals/plugin-eval-benchmark.schema.json");
  assert.deepEqual(schema.$defs.runner.properties.sandbox.enum, ["workspace-write"]);
  assert.deepEqual(schema.$defs.runner.properties.approvalPolicy.enum, ["never"]);
  assert.deepEqual(schema.$defs.workspace.properties.setupMode.enum, ["git-worktree"]);
  assert.deepEqual(schema.$defs.workspace.properties.preserve.enum, ["never"]);

  const pluginNames = fs
    .readdirSync(path.join(repoRoot, "source/plugins"), { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => entry.name)
    .sort();
  const benchmarkNames = fs
    .readdirSync(path.join(repoRoot, "source/evals/promptfoo/execution"))
    .filter((name) => name.endsWith(".json"))
    .map((name) => name.slice(0, -".json".length))
    .sort();

  assert.deepEqual(benchmarkNames, pluginNames);
  for (const pluginName of pluginNames) {
    const benchmark = readJson(`source/evals/promptfoo/execution/${pluginName}.json`);
    assert.equal(benchmark.targetName, pluginName);
    assert.equal(benchmark.runner.sandbox, "workspace-write");
    assert.equal(benchmark.runner.approvalPolicy, "never");
    assert.deepEqual(benchmark.runner.extraArgs, []);
    assert.equal(benchmark.workspace.setupMode, "git-worktree");
    assert.equal(benchmark.workspace.preserve, "never");
    assert.ok(benchmark.scenarios.length > 0);
    for (const scenario of benchmark.scenarios) {
      assert.match(scenario.userInput, /\bDo not\b.*\b(?:remote state|remote writes)\b/u);
    }
  }
});

test("scenario verifiers select benchmark commands with declared timeouts", (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "benchmark-verifiers-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  for (const entry of ["source", "tools", "docs", ".github"]) {
    fs.cpSync(path.join(repoRoot, entry), path.join(root, entry), { recursive: true,
      filter: (item) => !item.split(path.sep).some((part) => ["__pycache__", "node_modules"].includes(part)) });
  }
  const relativePath = "source/evals/promptfoo/execution/intellij-plugin-development.json";
  /** @type {Benchmark} */
  const source = readJson(relativePath);
  /** @param {(benchmark: Benchmark) => void} mutate */
  const validate = (mutate) => {
    const benchmark = structuredClone(source);
    mutate(benchmark);
    fs.writeFileSync(path.join(root, relativePath), JSON.stringify(benchmark));
    const result = spawnSync(process.execPath, [path.join(repoRoot, "tools/validate-source-graph.mjs"), "--repo", root], { encoding: "utf8" });
    return { status: result.status, output: result.stdout + result.stderr };
  };
  for (const mutate of /** @type {((benchmark: Benchmark) => void)[]} */ ([
    () => {},
    (benchmark) => { benchmark.scenarios[0].verifierCommands = [benchmark.verifiers.commands[0]]; },
  ])) {
    const accepted = validate(mutate);
    assert.equal(accepted.status, 0, accepted.output);
  }
  for (const [mutate, message] of /** @type {[(benchmark: Benchmark) => void, RegExp][]} */ ([
    [(benchmark) => { benchmark.scenarios[0].verifierCommands = ["./gradlew :backend-idea:check"]; }, /verifierCommands\[0\] must be git diff --check or a benchmark verifier command/u],
    [(benchmark) => { benchmark.scenarios[0].verifierCommands = []; }, /verifierCommands must be a non-empty array/u],
    [(benchmark) => { benchmark.scenarios[0].verifierCommands = ["git diff --check", "git diff --check"]; }, /verifierCommands\[1\] duplicates/u],
    [(benchmark) => { benchmark.verifiers.timeoutSeconds = { "./gradlew other": 60 }; }, /timeoutSeconds names .* outside verifiers\.commands/u],
    [(benchmark) => { benchmark.verifiers.timeoutSeconds = { "git diff --check": 601 }; }, /timeoutSeconds.*integer from 1 to 600/u],
  ])) {
    const rejected = validate(mutate);
    assert.equal(rejected.status, 1, rejected.output);
    assert.match(rejected.output, message);
  }
});

test("scenario skills resolve against the target and its delivery companion", (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "benchmark-provisioning-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  for (const entry of ["source", "tools", "docs", ".github"]) {
    fs.cpSync(path.join(repoRoot, entry), path.join(root, entry), { recursive: true,
      filter: (item) => !item.split(path.sep).some((part) => ["__pycache__", "node_modules"].includes(part)) });
  }
  const relativePath = "source/evals/promptfoo/execution/kotlin-engineering.json";
  /** @type {Benchmark} */
  const source = readJson(relativePath);
  /** @param {(scenario: Scenario) => void} mutate */
  const validate = (mutate) => {
    const benchmark = structuredClone(source);
    const scenario = benchmark.scenarios.find((item) => item.id === "kotlin-gradle-validation-natural-language");
    assert.ok(scenario?.requires);
    mutate(scenario);
    fs.writeFileSync(path.join(root, relativePath), JSON.stringify(benchmark));
    const result = spawnSync(process.execPath, [path.join(repoRoot, "tools/validate-source-graph.mjs"), "--repo", root], { encoding: "utf8" });
    return { status: result.status, output: result.stdout + result.stderr };
  };
  const accepted = validate(() => {});
  assert.equal(accepted.status, 0, accepted.output);
  for (const [mutate, message] of /** @type {[(scenario: Scenario) => void, RegExp][]} */ ([
    [(scenario) => { delete scenario.requires; }, /requires must be an array/u],
    [(scenario) => { scenario.requires = ["kotlin-engineering:kotlin-gradle-validation"]; }, /expected skill tdd must appear in requires or absent/u],
    [(scenario) => { scenario.requires?.push("repository-knowledge:controlled-technical-writing"); }, /cannot be provisioned/u],
    [(scenario) => { scenario.requires?.push("software-engineering:absent-skill"); }, /names no skill/u],
    [(scenario) => { scenario.requires?.push("tdd"); }, /PLUGIN:SKILL/u],
    [(scenario) => { scenario.absent = ["software-engineering:git-change-flow"]; }, /absent\[0\] .* is provisioned/u],
  ])) {
    const rejected = validate(mutate);
    assert.equal(rejected.status, 1, rejected.output);
    assert.match(rejected.output, message);
  }
});

test("raw Plugin Eval artifacts cannot enter source control", () => {
  const ignoreLines = fs
    .readFileSync(path.join(repoRoot, ".gitignore"), "utf8")
    .split(/\r?\n/u);
  assert.ok(ignoreLines.includes(".plugin-eval/"));

  const tracked = execFileSync("git", ["ls-files", "-z"], {
    cwd: repoRoot,
    encoding: "utf8",
  })
    .split("\0")
    .filter(Boolean);
  assert.deepEqual(
    tracked.filter((file) => file.split("/").includes(".plugin-eval")),
    [],
  );
});

test("CI validates benchmark definitions without executing agents", () => {
  const workflowRoot = path.join(repoRoot, ".github/workflows");
  const workflows = fs
    .readdirSync(workflowRoot)
    .filter((name) => name.endsWith(".yml") || name.endsWith(".yaml"))
    .map((name) => fs.readFileSync(path.join(workflowRoot, name), "utf8"))
    .join("\n");

  assert.match(workflows, /node tools\/validate-source-graph\.mjs/u);
  assert.doesNotMatch(workflows, /plugin-eval\s+benchmark/u);
});
