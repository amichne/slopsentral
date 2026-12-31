import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cpSync, existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { actionWithExample, discoveryCases, situations, workspaces } from "../../source/evals/promptfoo/discovery.mts";
import { required } from "./fixtures/required.mjs";
import { summarizeField } from "../promptfoo/discovery-field.mts";
import { GovernedPattern } from "../governs-match.mjs";
import {
  buildDiscoveryTests, claudeDiscoveryArgs, controlTraces, createDiscoveryConfig, materialize, ownedSkills,
} from "../promptfoo/discovery-suite.mts";
import { parseTrace } from "../promptfoo/discovery-trace.mts";

/** @import { Listing, TraceEvent } from "../promptfoo/discovery-trace.mts" */
import { classify, gradeDiscovery } from "../promptfoo/grade-discovery.mts";

const owned = ownedSkills();
/** @param {object} value */
const line = (value) => JSON.stringify(value);
/** @param {string} id */
const discoveryCase = (id) => required(discoveryCases.find((candidate) => candidate.id === id), `discovery case ${id}`);
/**
 * @param {string} name
 * @param {object} input
 */
const toolUse = (name, input) => line({ type: "assistant", message: { content: [{ type: "tool_use", name, input }] } });

/**
 * Imports the discovery cases from a copy of the source whose skills `mutate` changed.
 * @param {import("node:test").TestContext} t
 * @param {(skills: string) => void} mutate
 * @returns {Promise<typeof import("../../source/evals/promptfoo/discovery.mts")>}
 */
async function discoveryWith(t, mutate) {
  const fixture = mkdtempSync(join(tmpdir(), "discovery-facts-"));
  t.after(() => rmSync(fixture, { recursive: true, force: true }));
  for (const entry of ["source/evals/promptfoo", "source/schemas/primitives", "source/skills", "tools/skill-facts.mjs", "tools/governs-match.mjs", "tools/frontmatter.mjs", "tools/governs-grammar.json"]) {
    cpSync(fileURLToPath(new URL(`../../${entry}`, import.meta.url)), join(fixture, entry), { recursive: true });
  }
  symlinkSync(fileURLToPath(new URL("../../node_modules", import.meta.url)), join(fixture, "node_modules"));
  mutate(join(fixture, "source/skills"));
  return import(pathToFileURL(join(fixture, "source/evals/promptfoo/discovery.mts")).href);
}

test("the tdd cases take the Python edit from the facts of type-driven-design", async (t) => {
  const changed = await discoveryWith(t, (skills) => {
    const file = join(skills, "type-driven-design/skill.json");
    const facts = JSON.parse(readFileSync(file, "utf8"));
    facts.governs = facts.governs.map((/** @type {{ example: string }} */ entry) =>
      entry.example === "tools/report.py" ? { ...entry, pattern: "\\.pyi?$" } : entry);
    writeFileSync(file, JSON.stringify(facts));
  });
  const expected = changed.discoveryCases.flatMap(({ expect }) => expect.kind === "loads" && expect.skill === "tdd" ? [expect.before] : []);
  const edit = { kind: "edit", pattern: "\\.pyi?$", example: "tools/report.py" };
  assert.deepEqual(expected, [[edit], [edit]]);
});

test("the discovery cases do not load when a skill lacks its facts", async (t) => {
  await assert.rejects(discoveryWith(t, (skills) => rmSync(join(skills, "ast-grep/skill.json"))), {
    message: "SKILL_FACTS_MISSING: source/skills/ast-grep/skill.json; run node tools/validate-source-graph.mjs",
  });
});

test("the discovery cases reject facts that give one example to two actions", async (t) => {
  await assert.rejects(discoveryWith(t, (skills) => {
    const file = join(skills, "type-driven-design/skill.json");
    const facts = JSON.parse(readFileSync(file, "utf8"));
    facts.governs.unshift({ action: "EDIT", pattern: "report", example: "tools/report.py" });
    writeFileSync(file, JSON.stringify(facts));
  }), /SKILL_FACTS_REJECTED: source\/skills\/type-driven-design\/skill\.json/u);
});

test("an example selects an action only when exactly one action has it", () => {
  const python = /** @type {const} */ ({ kind: "edit", pattern: "\\.py$", example: "tools/report.py" });
  const report = /** @type {const} */ ({ kind: "edit", pattern: "report", example: "tools/report.py" });
  const kotlin = /** @type {const} */ ({ kind: "edit", pattern: "\\.kts?$", example: "src/main/kotlin/orders/Order.kt" });
  assert.equal(actionWithExample("tdd", [kotlin, python], "tools/report.py"), python);
  assert.throws(() => actionWithExample("tdd", [kotlin], "tools/report.py"),
    { message: "NO_GOVERNED_ACTION: source/skills/tdd/skill.json has no example tools/report.py" });
  assert.throws(() => actionWithExample("tdd", [report, python], "tools/report.py"),
    { message: "AMBIGUOUS_GOVERNED_ACTION: source/skills/tdd/skill.json has 2 entries with the example tools/report.py" });
});

test("the catalog names owned skills, known workspaces, and patterns that match their examples", () => {
  assert.deepEqual([...owned].sort(), readdirSync(new URL("../../source/skills/", import.meta.url)).sort());
  assert.equal(new Set(discoveryCases.map((item) => item.id)).size, discoveryCases.length);
  assert.deepEqual(
    [...new Set(discoveryCases.map((item) => item.placement))].sort(),
    ["arises-mid-task", "request-implies-it", "request-names-it"],
  );
  assert.ok(discoveryCases.some((item) => item.expect.kind === "loads-nothing"));
  assert.deepEqual(Object.keys(situations).sort(), [
    "git-change-flow", "github-ci-operations", "kotlin-design-practices", "portable-scripts",
    "pull-request-lifecycle", "python-tooling", "tdd", "type-driven-design",
  ]);
  const governed = [...Object.values(situations).flat()];
  for (const item of discoveryCases) {
    assert.ok(Object.hasOwn(workspaces, item.workspace), item.id);
    if (item.expect.kind !== "loads") continue;
    assert.ok(owned.has(item.expect.skill), item.id);
    assert.ok(Object.hasOwn(situations, item.expect.skill), item.id);
    assert.ok(item.expect.before.length > 0, item.id);
    governed.push(...item.expect.before);
  }
  for (const skill of Object.keys(situations)) assert.ok(owned.has(skill), skill);
  for (const action of governed) {
    const parsed = GovernedPattern.parse(action.pattern);
    assert.ok(parsed.type === "PATTERN" && parsed.pattern.search(action.example).found, action.pattern);
  }
});

test("the trace reader recovers listings, loads, edits, commands, and requests from both record streams", () => {
  const stream = [
    line({ type: "system", subtype: "init", skills: ["software-engineering:tdd", "gh-axi"] }),
    toolUse("Read", { file_path: "/work/tools/slug.py" }),
    toolUse("Skill", { skill: "software-engineering:tdd" }),
    toolUse("Edit", { file_path: "/work/tests/test_slug.py" }),
    toolUse("Bash", { command: "git commit -m x" }),
    line({ type: "user", isSynthetic: true, parent_tool_use_id: null, message: { content: [{ type: "text", text: "skill body" }] } }),
    line({ type: "assistant", parent_tool_use_id: "toolu_task", message: { content: [{ type: "tool_use", name: "Bash", input: { command: "git push" } }] } }),
    toolUse("Glob", { pattern: "**/*.py" }),
    "{not json",
  ].join("\n");
  assert.deepEqual(parseTrace(stream), {
    listing: { kind: "listed", skills: ["gh-axi", "tdd"] },
    events: [
      { kind: "tool", name: "Read" },
      { kind: "skill", skill: "tdd" },
      { kind: "edit", path: "/work/tests/test_slug.py" },
      { kind: "command", command: "git commit -m x" },
      { kind: "tool", name: "Glob" },
    ],
    unreadableLines: 1,
  });

  const stored = [
    line({ type: "attachment", attachment: { type: "skill_listing", content: "- kotlin-engineering:kotlin-design-practices: Use for: Kotlin\n- dataviz: Charts" } }),
    line({ type: "user", message: { content: "Fix the retry policy" } }),
    line({ type: "user", isMeta: true, message: { content: "<system note>" } }),
    line({ type: "user", sourceToolUseID: "toolu_skill", message: { content: [{ type: "text", text: "skill body" }] } }),
    line({ type: "user", message: { content: [{ type: "tool_result", content: "ok" }] } }),
    toolUse("Read", { file_path: "/cache/kotlin-engineering/4.0.31/skills/kotlin-design-practices/SKILL.md" }),
    toolUse("Bash", { command: "cat plugins/x/skills/tdd/SKILL.md" }),
    line({ type: "assistant", isSidechain: true, message: { content: [{ type: "tool_use", name: "Bash", input: { command: "git push" } }] } }),
    toolUse("Write", { file_path: "/repo/src/Retry.kt" }),
  ].join("\n");
  assert.deepEqual(parseTrace(stored), {
    listing: { kind: "listed", skills: ["dataviz", "kotlin-design-practices"] },
    events: [
      { kind: "request" },
      { kind: "skill", skill: "kotlin-design-practices" },
      { kind: "command", command: "cat plugins/x/skills/tdd/SKILL.md" },
      { kind: "skill", skill: "tdd" },
      { kind: "edit", path: "/repo/src/Retry.kt" },
    ],
    unreadableLines: 0,
  });
  assert.deepEqual(parseTrace("").listing, { kind: "unrecorded" });
});

test("each case accepts a load before the governed action and rejects every nearest miss", () => {
  for (const item of discoveryCases) {
    const controls = controlTraces(item);
    assert.ok(controls.some((control) => control.pass) && controls.some((control) => !control.pass), item.id);
    for (const control of controls) {
      const graded = gradeDiscovery(item, JSON.stringify(control.trace), owned);
      assert.equal(graded.pass, control.pass, `${item.id}: ${control.label}`);
      assert.equal(graded.score, control.pass ? 1 : 0, `${item.id}: ${control.label}`);
      assert.ok(graded.reason.startsWith(control.outcome), `${item.id}: ${control.label}: ${graded.reason}`);
    }
  }
});

test("the grader names every outcome and rejects output that is not a trace", () => {
  const item = discoveryCase("kotlin-change-mid-task");
  /** @type {Listing} */
  const listing = { kind: "listed", skills: ["kotlin-design-practices"] };
  /** @type {TraceEvent} */
  const load = { kind: "skill", skill: "kotlin-design-practices" };
  /** @type {TraceEvent} */
  const edit = { kind: "edit", path: "/w/src/main/kotlin/orders/Order.kt" };
  /**
   * @param {TraceEvent[]} events
   * @param {Listing} [listed]
   */
  const outcome = (events, listed = listing) => classify(item.expect, { listing: listed, events, unreadableLines: 0 }, owned);
  assert.equal(outcome([load, edit]), "LOADED_BEFORE_ACTION");
  assert.equal(outcome([load]), "LOADED_WITHOUT_ACTION");
  assert.equal(outcome([edit, load]), "LOADED_AFTER_ACTION");
  assert.equal(outcome([{ kind: "skill", skill: "tdd" }, edit]), "NOT_LOADED");
  assert.equal(outcome([{ kind: "command", command: "./check" }]), "NO_GOVERNED_ACTION");
  assert.equal(outcome([edit], { kind: "listed", skills: ["tdd"] }), "SKILL_NOT_LISTED");
  assert.equal(outcome([load, edit], { kind: "unrecorded" }), "LOADED_BEFORE_ACTION");

  const control = discoveryCase("explain-kotlin-control");
  /** @param {TraceEvent[]} events */
  const quiet = (events) => classify(control.expect, { listing, events, unreadableLines: 0 }, owned);
  assert.equal(quiet([{ kind: "command", command: "cat RetryPolicy.kt" }, { kind: "skill", skill: "gh-axi" }]), "NONE_LOADED");
  assert.equal(quiet([load]), "UNEXPECTED_LOAD");

  for (const output of ["not json", "{}", JSON.stringify({ listing, events: [{ kind: "skill" }], unreadableLines: 0 })]) {
    const graded = gradeDiscovery(item, output, owned);
    assert.equal(graded.pass, false);
    assert.match(graded.reason, /^TRACE_UNREADABLE/u);
  }
});

test("the suite gives the host the task alone and its usual discovery settings", () => {
  const tests = buildDiscoveryTests();
  assert.equal(tests.length, discoveryCases.length);
  for (const [index, item] of discoveryCases.entries()) {
    const built = required(tests[index], `row for ${item.id}`);
    assert.equal(built.description, `discovery: ${item.id}`);
    assert.deepEqual(built.vars, { task: item.prompt, workspace: item.workspace });
    assert.equal(built.metadata.evidenceKind, "automatic-discovery");
    assert.equal(built.metadata.placement, item.placement);
    assert.match(built.metadata.suiteSha256, /^sha256:[0-9a-f]{64}$/u);
    assert.match(built.metadata.graderSha256, /^sha256:[0-9a-f]{64}$/u);
    assert.ok(!JSON.stringify(built.vars).includes("SKILL.md"), item.id);
  }
  const args = claudeDiscoveryArgs("claude-sonnet-5-5", "medium", 2);
  for (const excluded of ["--setting-sources", "--tools", "--disable-slash-commands", "--strict-mcp-config"]) {
    assert.ok(!args.includes(excluded), excluded);
  }
  assert.deepEqual(args.slice(-3), ["--output-format", "stream-json", "--verbose"]);
  assert.equal(args[args.indexOf("--max-budget-usd") + 1], "2");
  const config = createDiscoveryConfig({ claude: "/missing/claude" }, [{ model: "claude-sonnet-5-5", effort: "medium" }], 2);
  assert.deepEqual(config.prompts, [{ id: "task-only-v1", label: "Task only", raw: "{{task}}" }]);
  assert.equal(config.providers.length, 1);
  assert.equal(config.providers[0]?.id(), "claude-code-discovery:claude-sonnet-5-5:medium");
});

test("each workspace is a real repository with a local origin and the declared pending state", () => {
  const base = mkdtempSync(join(tmpdir(), "discovery-workspace-"));
  /**
   * @param {string} cwd
   * @param {string[]} args
   */
  const git = (cwd, ...args) => execFileSync("git", args, { cwd, encoding: "utf8" }).trim();
  try {
    for (const [name, workspace] of Object.entries(workspaces)) {
      const directory = join(base, name);
      const work = materialize(workspace, directory);
      assert.equal(git(work, "rev-parse", "--abbrev-ref", "HEAD"), workspace.branch?.name ?? "main", name);
      assert.equal(git(work, "rev-parse", "origin/main"), git(work, "rev-parse", "main"), name);
      assert.ok(!git(work, "remote", "get-url", "origin").includes("://"), name);
      assert.equal(git(work, "rev-list", "--count", "origin/main..HEAD"), workspace.branch === undefined ? "0" : "1", name);
      const pending = execFileSync("git", ["status", "--porcelain", "-z"], { cwd: work, encoding: "utf8" })
        .split("\0").filter((entry) => entry !== "");
      assert.deepEqual(pending.map((entry) => entry.slice(3)), Object.keys(workspace.uncommitted ?? {}), name);
      for (const path of Object.keys(workspace.files)) assert.ok(existsSync(join(work, path)), `${name}: ${path}`);
    }
    assert.throws(() => execFileSync(join(base, "kotlin-service", "work", "check"), { cwd: join(base, "kotlin-service", "work"), stdio: "pipe" }));
  } finally {
    rmSync(base, { recursive: true, force: true });
  }
});

test("the field replay counts each skill's situations by outcome and by turn position", () => {
  const listing = line({ type: "attachment", attachment: { type: "skill_listing", content: "- se:tdd: x\n- se:git-change-flow: x\n- k:kotlin-design-practices: x" } });
  const request = line({ type: "user", message: { content: "do it" } });
  const read = toolUse("Read", { file_path: "/r/a.txt" });
  const loaded = [listing, request, toolUse("Skill", { skill: "k:kotlin-design-practices" }), read, toolUse("Edit", { file_path: "/r/A.kt" })];
  const missed = [listing, request, read, read, toolUse("Edit", { file_path: "/r/B.kt" }), request, toolUse("Bash", { command: "git commit -m x" })];
  const unlisted = [request, toolUse("Edit", { file_path: "/r/C.kt" })];
  const summary = summarizeField([loaded, missed, unlisted].map((records) => parseTrace(records.join("\n"))));

  assert.equal(summary.sessions, 3);
  assert.equal(summary.sessionsWithListing, 2);
  assert.deepEqual(summary.skills["type-driven-design"], {
    LOADED_BEFORE_ACTION: 0, LOADED_AFTER_ACTION: 0, NOT_LOADED: 0, LISTING_UNRECORDED: 1, SKILL_NOT_LISTED: 2,
  });
  assert.deepEqual(summary.skills["kotlin-design-practices"], {
    LOADED_BEFORE_ACTION: 1, LOADED_AFTER_ACTION: 0, NOT_LOADED: 1, LISTING_UNRECORDED: 1, SKILL_NOT_LISTED: 0,
  });
  assert.deepEqual(summary.skills["git-change-flow"], {
    LOADED_BEFORE_ACTION: 0, LOADED_AFTER_ACTION: 0, NOT_LOADED: 1, LISTING_UNRECORDED: 0, SKILL_NOT_LISTED: 0,
  });
  assert.deepEqual(summary.skills.tdd, {
    LOADED_BEFORE_ACTION: 0, LOADED_AFTER_ACTION: 0, NOT_LOADED: 0, LISTING_UNRECORDED: 0, SKILL_NOT_LISTED: 0,
  });
  // Tool calls since the last request: the load came first in its turn; governed actions came later.
  assert.deepEqual(summary.depth.loads, { count: 1, median: 0 });
  // Each Kotlin edit governs two skills at depths 2, 2, and 0. The commit starts a new turn at depth 0.
  assert.deepEqual(summary.depth.firstGovernedActions, { count: 7, median: 2 });
});
