import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { loadCatalog, pluginClosure } from "../catalog.mjs";

const repoRoot = path.resolve(import.meta.dirname, "../..");

/** @param {string} relativePath */
function read(relativePath) {
  return fs.readFileSync(path.join(repoRoot, relativePath), "utf8");
}

/** @param {string} relativePath */
function readJson(relativePath) {
  return JSON.parse(read(relativePath));
}

/**
 * @param {string} name
 * @returns {import("../source-types.mts").PluginManifest}
 */
function plugin(name) {
  return readJson(`source/plugins/${name}/plugin.json`);
}

const catalog = loadCatalog(repoRoot);
/** @param {string} name */
function instructions(name) {
  return [...pluginClosure(catalog, plugin(name)).refs.values()].filter(ref => ref.type === "INSTRUCTION");
}

/**
 * @template {{ name: string }} Primitive
 * @param {Primitive[] | undefined} primitives
 * @param {string} name
 */
function primitiveByName(primitives, name) {
  return primitives?.find((primitive) => primitive.name === name);
}

/** @param {string} markdown */
function withoutFencedCode(markdown) {
  return markdown.replace(/^```[^\n]*\n[\s\S]*?^```\s*$/gmu, "");
}

test("semantic concepts stay deferred while hooks reference concise canonical instructions", () => {
  const retiredContextHooks = [
    "type-safety-context",
    "schema-driven-design-context",
    "kotlin-code-correctness-context",
    "kotlin-repository-engineering-context",
  ];
  const pluginNames = fs
    .readdirSync(path.join(repoRoot, "source/plugins"), { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => entry.name);

  for (const pluginName of pluginNames) {
    const manifest = plugin(pluginName);
    const conceptInstructions = manifest.instructions?.filter(({ path: primitivePath }) =>
      primitivePath.startsWith("concepts/"),
    );
    assert.deepEqual(
      conceptInstructions,
      [],
      `${pluginName} must not compose concepts as passive instructions`,
    );
  }

  for (const hookName of retiredContextHooks) {
    assert.equal(fs.existsSync(path.join(repoRoot, `source/hooks/${hookName}.hook.json`)), false);
    assert.equal(fs.existsSync(path.join(repoRoot, `source/hooks/codex/${hookName}.hooks.json`)), false);
  }

  for (const name of ["software-engineering-context"]) {
    assert.equal(fs.existsSync(path.join(repoRoot, `source/hooks/${name}.hook.json`)), false);
  }
  assert.deepEqual(
    instructions("software-engineering").map(({ name }) => name).sort(),
    ["agent-conduct", "type-driven-design"],
  );
  assert.deepEqual(instructions("kotlin-engineering"), []);
  assert.deepEqual(instructions("developer-tooling"), []);
  assert.equal(
    primitiveByName(plugin("developer-tooling").skills, "openapi-contract-authoring")?.path,
    "skills/openapi-contract-authoring",
  );

  const typeSafetyWords = read("source/concepts/type-safety/core.md").split(/\s+/u).length;
  assert.ok(typeSafetyWords <= 1000, `type-safety must stay compact; found ${typeSafetyWords} words`);
});

test("only agent conduct and type-driven design are installed as non-concept instructions", () => {
  const owners = new Map();
  for (const entry of fs.readdirSync(path.join(repoRoot, "source/plugins"), { withFileTypes: true })) {
    if (!entry.isDirectory()) continue;
    for (const instruction of instructions(entry.name)) {
      owners.set(instruction.name, [...(owners.get(instruction.name) ?? []), entry.name]);
    }
  }
  assert.equal(owners.has("type-safety"), false);
  assert.equal(owners.has("schema-driven-design"), false);
  assert.equal(owners.has("kotlin-code-correctness"), false);
  assert.equal(owners.has("kotlin-repository-engineering"), false);
  assert.equal(owners.has("agent-execution"), false);
  assert.equal(owners.has("engineering-design"), false);
  assert.equal(owners.has("kotlin-engineering"), false);
  assert.equal(owners.has("api-contract-design"), false);
  assert.deepEqual([...owners].sort(), [
    ["agent-conduct", ["software-engineering"]],
    ["type-driven-design", ["software-engineering"]],
  ]);
});

test("skill resources are skill-local and concepts stay deferred", () => {
  const skillFiles = fs
    .readdirSync(path.join(repoRoot, "source/skills"), { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => `source/skills/${entry.name}/SKILL.md`)
    .filter((relativePath) => fs.existsSync(path.join(repoRoot, relativePath)));

  for (const relativePath of skillFiles) {
    const skillRoot = path.dirname(path.join(repoRoot, relativePath));
    const markdown = withoutFencedCode(read(relativePath));
    assert.doesNotMatch(
      markdown,
      /`concepts\/(?:type-safety|schema-driven-design|kotlin-code-correctness|kotlin-repository-engineering)\/core\.md`/u,
      `${relativePath} must not resolve repository concepts relative to an installed skill`,
    );
    assert.doesNotMatch(
      markdown,
      /`skills\/(?!\*)[a-z0-9-]+(?:\/[^`]*)?`/u,
      `${relativePath} must address another installed skill by name, not by a repository-relative path`,
    );
    for (const match of markdown.matchAll(/\[[^\]]*\]\(([^)]+)\)/gu)) {
      const [target = ""] = (match[1] ?? "").split("#", 1);
      if (!target || /^(?:[a-z][a-z0-9+.-]*:|\/)/iu.test(target)) continue;
      if (!/^(?:agents|assets|references|scripts)\//u.test(target)) continue;
      const resource = path.resolve(skillRoot, target);
      assert.ok(
        resource.startsWith(`${skillRoot}${path.sep}`),
        `${relativePath} resource link must remain inside its skill: ${target}`,
      );
      assert.ok(fs.existsSync(resource), `${relativePath} resource link must exist: ${target}`);
    }
  }
});

for (const [owner, references] of Object.entries({
  "type-driven-design": [
    "principles.md",
    "total-functions.md",
    "api-boundaries.md",
    "domain-values.md",
    "closed-outcomes.md",
    "state-and-capability-modeling.md",
    "module-boundaries.md",
  ],
  "semantic-ratchet": [
    "proof-discipline.md",
    "audit-checklist.md",
    "refactor-playbook.md",
  ],
})) {
  test(`${owner} routes to its own bundled design references`, () => {
    /** @type {import("../source-types.mts").Marketplace} */
    const marketplace = readJson("source/adaptable.marketplace.json");
    assert.equal(primitiveByName(marketplace.skills, owner)?.path, `skills/${owner}`);
    assert.equal(primitiveByName(plugin("software-engineering").skills, owner)?.path, `skills/${owner}`);
    const skill = read(`source/skills/${owner}/SKILL.md`);

    for (const reference of references) {
      assert.ok(skill.includes(`(references/${reference})`), reference);
      assert.ok(fs.existsSync(path.join(repoRoot, "source/skills", owner, "references", reference)), reference);
    }

    const consumers = fs
      .readdirSync(path.join(repoRoot, "source/plugins"), { withFileTypes: true })
      .filter((entry) => entry.isDirectory())
      .map((entry) => entry.name)
      .filter((name) => primitiveByName(plugin(name).skills, owner));
    assert.deepEqual(consumers, ["software-engineering"]);
  });
}

test("Kotlin semantic routing stays external-tool neutral", () => {
  const correctness = read("source/skills/kotlin-design-practices/SKILL.md");
  const routing = read("source/evals/routing/kotlin-engineering-workflows.json");

  assert.doesNotMatch(correctness, /\bkast\b/i);
  assert.doesNotMatch(routing, /\bkast\b/i);
});
