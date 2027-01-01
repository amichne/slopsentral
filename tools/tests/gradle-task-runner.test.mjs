import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import test from "node:test";

const repoRoot = path.resolve(import.meta.dirname, "../..");
const runner = path.join(repoRoot, "source/skills/kotlin-gradle-validation/scripts/run_gradle_task.py");

/**
 * @param {import("node:test").TestContext} context
 * @param {number} exitCode
 * @param {string} output
 */
function gradleProject(context, exitCode, output) {
  const directory = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "slopsentral-gradle-runner-")));
  context.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  fs.writeFileSync(path.join(directory, "gradlew"), [
    "#!/usr/bin/env node",
    `console.log(${JSON.stringify(output)});`,
    `process.exit(${exitCode});`,
    "",
  ].join("\n"), { mode: 0o755 });
  return directory;
}

/** @param {string[]} args */
function run(...args) {
  return spawnSync(runner, args, { cwd: repoRoot, encoding: "utf8" });
}

test("Gradle runner keeps its evidence in the requested log directory", (context) => {
  const directory = gradleProject(context, 0, "BUILD SUCCESSFUL");
  const logDirectory = path.join(directory, "handoff");

  const result = run("--repo", directory, "--task", ":app:test", "--log-dir", logDirectory);

  assert.equal(result.status, 0, result.stderr);
  const evidence = JSON.parse(result.stdout);
  assert.equal(evidence.exitCode, 0);
  assert.equal(evidence.task, ":app:test");
  assert.equal(path.dirname(evidence.logFile), logDirectory);
  assert.equal(fs.existsSync(evidence.logFile), true);
});

test("Gradle runner surfaces compilation errors before JUnit reports exist", (context) => {
  const directory = gradleProject(context, 1, [
    "e: file:///ExampleTest.kt:8:9 Unresolved reference 'expectedBehavior'",
    "FAILURE: Build failed with an exception.",
    "* What went wrong:",
    "Execution failed for task ':app:compileTestKotlin'.",
    "BUILD FAILED in 1s",
  ].join("\n"));

  const result = run("--repo", directory, "--task", ":app:test");

  assert.equal(result.status, 1);
  assert.match(JSON.parse(result.stdout).failureSummary, /Unresolved reference 'expectedBehavior'/);
});
