import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";
import { cases } from "../../source/evals/promptfoo/cases.mts";
import { gradeDecision } from "../promptfoo/grade.mts";
import { required } from "./fixtures/required.mjs";
import { buildTests, createConfig, decisionPlans, renderTask } from "../promptfoo/suite.mts";
import { prepareRuntime } from "../promptfoo/runtime.mts";
import { existsSync, lstatSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const explanation = "The chosen action preserves the stated invariant and its evidence limit.";

test("each authored oracle accepts its legal answer and rejects every nearest wrong choice", () => {
  assert.ok(cases.length >= 12);
  assert.equal(new Set(cases.map((item) => item.skill)).size, 24);
  assert.equal(new Set(cases.map((item) => item.id)).size, cases.length);
  for (const item of cases) {
    assert.ok(item.expected.length > 0, item.id);
    assert.equal(new Set(item.expected).size, item.expected.length, item.id);
    assert.ok(item.expected.every((choice) => Object.hasOwn(item.choices, choice)), item.id);
    assert.ok(Object.keys(item.choices).length > item.expected.length, item.id);
    const answer = { selected: item.expected, reason: explanation };
    assert.equal(gradeDecision(item, JSON.stringify(answer)).pass, true, item.id);
    for (const choice of Object.keys(item.choices)) {
      const changed = item.expected.includes(choice)
        ? item.expected.filter((selected) => selected !== choice)
        : [...item.expected, choice];
      assert.equal(
        gradeDecision(item, JSON.stringify({ ...answer, selected: changed })).pass,
        false,
        `${item.id}: toggled ${choice}`,
      );
    }
  }
});

test("live configuration renders source skills, hides the oracle, and carries content identities", () => {
  const tests = buildTests();
  const coreConfig = createConfig({ codexHome: "/isolated/codex", workspace: "/isolated/workspace" }, decisionPlans.paired());
  assert.equal(tests.length, cases.length);
  assert.equal(coreConfig.sharing, false);
  assert.equal(coreConfig.providers[0]?.config.sandbox_mode, "read-only");
  for (const [index, item] of cases.entries()) {
    const row = required(tests[index], `row for ${item.id}`);
    assert.ok(row.vars.task.includes(`name: ${item.skill}`) || row.vars.task.includes(`name: "${item.skill}"`));
    assert.ok(row.vars.task.includes(item.scenario));
    assert.equal(row.vars.task.includes(item.rationale), false);
    assert.equal(row.vars.controlTask.includes("name: " + item.skill), false);
    assert.equal(row.vars.controlTask.includes(item.rationale), false);
    assert.ok(row.vars.controlTask.includes(item.scenario));
    assert.deepEqual(Object.keys(row.vars), ["task", "controlTask"]);
    for (const field of /** @type {const} */ (["skillSha256", "suiteSha256", "graderSha256", "taskSha256", "controlTaskSha256"])) {
      assert.match(row.metadata[field], /^sha256:[a-f0-9]{64}$/u);
    }
    assert.deepEqual(row.metadata.referenceSources, (item.references ?? []).map((reference) => {
      const path = `source/skills/${item.skill}/${reference}`;
      const text = readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
      assert.ok(row.vars.task.includes(text), `${item.id}: supplied reference`);
      assert.equal(row.vars.controlTask.includes(text), false, `${item.id}: reference-free control`);
      return { path, sha256: `sha256:${createHash("sha256").update(text).digest("hex")}` };
    }));
    assert.equal(renderTask(item, "candidate skill").includes("candidate skill"), true);
  }
});

test("the design comparison changes only the supplied guidance and keeps the same oracle", () => {
  const runtime = { codexHome: "/isolated/codex", workspace: "/isolated/workspace" };
  const paired = createConfig(runtime, decisionPlans.paired());
  const comparison = createConfig(runtime, decisionPlans["design-comparison"]({
    layout: "legacy",
    readBaseline: (path) => {
      assert.ok(!path.includes("skills/type-driven-design/"), path);
      return `previous guidance from ${path}`;
    },
  }));
  assert.deepEqual(comparison.prompts.map(p => p.raw), ["{{task}}", "{{baselineTask}}", "{{controlTask}}"]);
  assert.deepEqual(comparison.providers, paired.providers);
  const design = cases.filter(item => item.skill === "type-driven-design");
  assert.ok(design.length > 0);
  assert.deepEqual(comparison.tests.map(row => row.metadata.caseId), design.map(item => item.id));
  for (const [index, row] of comparison.tests.entries()) {
    const item = required(design[index], `design case ${index}`);
    const { task, baselineTask, controlTask } = row.vars;
    assert.ok(task.includes("name: type-driven-design"));
    assert.ok(task.includes("name: semantic-ratchet"));
    assert.ok(!task.includes("previous guidance from"));
    assert.ok(baselineTask.includes("previous guidance from source/instructions/type-driven-design.md"));
    assert.ok(baselineTask.includes("previous guidance from source/skills/semantic-ratchet/SKILL.md"));
    const suppliedSources = { task: row.metadata.candidateSources, baselineTask: row.metadata.baselineSources };
    for (const key of /** @type {const} */ (["task", "baselineTask"])) {
      const sources = suppliedSources[key];
      for (const { path, sha256 } of sources) {
        const text = key === "task" ? readFileSync(new URL(`../../${path}`, import.meta.url), "utf8") : `previous guidance from ${path}`;
        assert.ok(row.vars[key].includes(text));
        assert.equal(sha256, `sha256:${createHash("sha256").update(text).digest("hex")}`);
      }
      if (item.designContext) assert.ok(sources.some(file => file.path === `source/skills/${item.designContext}/SKILL.md`));
    }
    if (item.references?.includes("references/total-functions.md")) {
      assert.ok(baselineTask.includes("previous guidance from source/skills/semantic-ratchet/references/proof-discipline.md"));
    }
    assert.equal(controlTask, renderTask(item, "No skill instructions are supplied. Use your usual engineering judgment."));
    for (const prompt of [task, baselineTask, controlTask]) {
      assert.equal(prompt.split("<case>")[1], controlTask.split("<case>")[1]);
      assert.ok(!prompt.includes(item.rationale));
    }
    for (const key of /** @type {const} */ (["task", "baselineTask", "controlTask"])) {
      assert.equal(row.metadata[`${key}Sha256`], `sha256:${createHash("sha256").update(row.vars[key]).digest("hex")}`);
    }
    const grade = row.assert[0].value;
    assert.equal(grade(JSON.stringify({ selected: item.expected, reason: explanation })).pass, true);
    assert.equal(grade(JSON.stringify({ selected: item.expected.slice(1), reason: explanation })).pass, false);
  }
});

test("a baseline with the design skill uses the same source selection as the candidate", () => {
  const runtime = { codexHome: "/isolated/codex", workspace: "/isolated/workspace" };
  for (const kind of /** @type {const} */ (["design-comparison", "design-sketches"])) {
    /** @type {{ tests: { vars: { task: string, baselineTask: string }, metadata: { baselineSources: object[], candidateSources: object[] } }[] }} */
    const config = decisionPlans[kind]({
      layout: "split",
      readBaseline: path => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8"),
    });
    for (const { vars, metadata } of config.tests) {
      assert.deepEqual(metadata.baselineSources, metadata.candidateSources);
      assert.equal(vars.baselineTask, vars.task);
    }
  }
});

const promptKeys = /** @type {const} */ (["task", "baselineTask", "controlTask"]);

test("open designs reuse each comparison's guidance without choices or automatic grades", () => {
  const runtime = { codexHome: "/isolated/codex", workspace: "/isolated/workspace" };
  /** @param {string} path */
  const readBaseline = path => `previous guidance from ${path}`;
  const decisions = createConfig(runtime, decisionPlans["design-comparison"]({ layout: "legacy", readBaseline }));
  const sketches = createConfig(runtime, decisionPlans["design-sketches"]({ layout: "legacy", readBaseline }));
  assert.deepEqual(sketches.prompts, decisions.prompts);
  assert.deepEqual(sketches.providers, decisions.providers);
  assert.deepEqual(sketches.tests.map(row => row.metadata.caseId), [
    "design-schema-binding", "design-partial-effects", "refactor-fold-evolution", "design-recovery-entry",
  ]);
  /** @param {string} task */
  const guidance = task => required(task.split("<skill>")[1], "supplied guidance").split("</skill>")[0];
  for (const row of sketches.tests) {
    const decision = required(decisions.tests.find(d => d.metadata.caseId === row.metadata.caseId), row.metadata.caseId);
    assert.equal(row.metadata.evidenceKind, "manual-design-sketch");
    assert.ok(!("assert" in row));
    const question = required(row.vars.controlTask.split("</skill>")[1], "question");
    assert.ok(question.length > 100);
    for (const key of promptKeys) {
      const prompt = row.vars[key];
      assert.ok(!prompt.includes("<case>"));
      assert.equal(prompt.split("</skill>")[1], question);
      assert.equal(guidance(prompt), guidance(decision.vars[key]));
      assert.equal(row.metadata.digests[key], `sha256:${createHash("sha256").update(prompt).digest("hex")}`);
    }
  }
});

test("Kotlin proposals change only the response format and require independent compilation", () => {
  const runtime = { codexHome: "/isolated/codex", workspace: "/isolated/workspace" };
  /** @type {import("../promptfoo/suite.mts").Baseline} */
  const baseline = { layout: "split", readBaseline: path => `earlier version of ${path}` };
  const sketches = createConfig(runtime, decisionPlans["design-sketches"](baseline));
  const kotlin = createConfig(runtime, decisionPlans["design-kotlin"](baseline));
  assert.deepEqual(kotlin.prompts, sketches.prompts);
  assert.deepEqual(kotlin.providers, sketches.providers);
  assert.equal(kotlin.tests.length, sketches.tests.length);
  for (const [index, row] of kotlin.tests.entries()) {
    const sketch = required(sketches.tests[index], `sketch ${index}`);
    assert.ok(!("assert" in row));
    assert.equal(row.metadata.evidenceKind, "kotlin-proposal");
    for (const key of promptKeys) {
      const prompt = row.vars[key];
      assert.match(prompt, /standalone Kotlin/);
      assert.equal(prompt.split("<skill>")[1], sketch.vars[key].split("<skill>")[1]);
      assert.notEqual(row.metadata.digests[key], sketch.metadata.digests[key]);
    }
  }
});

test("runtime reuses only the login and removes its temporary files", () => {
  const source = mkdtempSync(join(tmpdir(), "promptfoo-auth-control-"));
  const authPath = join(source, "auth.json");
  writeFileSync(authPath, "synthetic auth fixture");
  writeFileSync(join(source, "config.toml"), "personal config must not enter the eval");
  const runtime = prepareRuntime(authPath);
  try {
    assert.deepEqual(readdirSync(runtime.codexHome), ["auth.json"]);
    assert.ok(lstatSync(join(runtime.codexHome, "auth.json")).isSymbolicLink());
    assert.deepEqual(readdirSync(runtime.workspace), []);
    assert.equal(readFileSync(join(runtime.codexHome, "auth.json"), "utf8"), "synthetic auth fixture");
    runtime.dispose();
    assert.equal(existsSync(runtime.codexHome), false);
    assert.equal(readFileSync(authPath, "utf8"), "synthetic auth fixture");
  } finally {
    runtime.dispose();
    rmSync(source, { recursive: true, force: true });
  }
});

test("decision requests use textual JSON and preserve independent strict grading", () => {
  const config = createConfig({ codexHome: "/isolated/codex", workspace: "/isolated/workspace" }, decisionPlans.paired());
  const provider = required(config.providers[0], "provider");
  assert.equal(provider.id, "openai:codex-sdk");
  assert.equal(provider.config.model, "gpt-6-sol");
  assert.equal(provider.config.model_reasoning_effort, "low");
  assert.equal(Object.hasOwn(provider.config, "output_schema"), false);
  const row = required(config.tests[0], "first row");
  assert.ok(row.vars.task.includes('Return only JSON with exactly two fields:'));
  assert.ok(row.vars.controlTask.includes('Return only JSON with exactly two fields:'));
  const grade = row.assert[0].value;
  const answer = { selected: required(cases[0], "first case").expected, reason: explanation };
  assert.equal(grade(JSON.stringify(answer)).pass, true);
  assert.equal(grade(JSON.stringify({ ...answer, extra: true })).pass, false);
  assert.equal(grade(JSON.stringify({ ...answer, selected: [17] })).pass, false);
  assert.equal(grade(JSON.stringify({ ...answer, selected: ["UNKNOWN"] })).pass, false);
});

test("API-key runtime needs no login file", () => {
  const runtime = prepareRuntime(join(tmpdir(), "absent-promptfoo-auth", "auth.json"));
  try {
    assert.deepEqual(readdirSync(runtime.codexHome), []);
  } finally {
    runtime.dispose();
  }
});

test("malformed, invented, duplicate, and extra output cannot pass", () => {
  const item = required(cases[0], "first case");
  for (const output of [
    "not JSON", null, [], 17, "null", "{}",
    JSON.stringify({ selected: item.expected, reason: "" }),
    JSON.stringify({ selected: item.expected }),
    JSON.stringify({ reason: explanation }),
    JSON.stringify({ selected: item.expected.join(","), reason: explanation }),
    JSON.stringify({ selected: [17], reason: explanation }),
    JSON.stringify({ selected: item.expected, reason: 123 }),
    JSON.stringify({ selected: [...item.expected, item.expected[0]], reason: explanation }),
    JSON.stringify({ selected: ["UNKNOWN"], reason: explanation }),
    JSON.stringify({ selected: item.expected, reason: explanation, extra: true }),
  ]) {
    assert.equal(gradeDecision(item, output).pass, false, JSON.stringify(output));
  }
});
