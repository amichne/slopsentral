import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

const repoRoot = path.resolve(import.meta.dirname, "../..");

/** @param {string} relativePath */
function readJson(relativePath) {
  return JSON.parse(fs.readFileSync(path.join(repoRoot, relativePath), "utf8"));
}

/**
 * @param {string} name
 * @returns {import("../source-types.mts").PluginManifest}
 */
function plugin(name) {
  return readJson(`source/plugins/${name}/plugin.json`);
}

test("IntelliJ profile shares Directory Design and selects each hook once", () => {
  const intellij = plugin("intellij-plugin-development");
  assert.deepEqual(intellij.skills?.map(({ name }) => name), [
    "intellij-plugin-delivery",
    "intellij-platform-testing",
    "intellij-psi-indexing",
  ]);
  assert.deepEqual(intellij.instructions, []);
  assert.deepEqual(intellij.hooks, []);

  const profile = readJson("source/profiles/intellij-plugin-default.json");
  assert.deepEqual(profile.plugins, [
    "software-engineering",
    "kotlin-engineering",
    "intellij-plugin-development",
  ]);
  assert.equal(profile.hookPolicy.mode, "ADVISORY");

  const skillOwners = new Map();
  const hookOwners = new Map();
  for (const pluginName of profile.plugins) {
    const manifest = plugin(pluginName);
    for (const skill of manifest.skills ?? []) {
      skillOwners.set(skill.name, [...(skillOwners.get(skill.name) ?? []), pluginName]);
    }
    for (const hook of manifest.hooks ?? []) {
      hookOwners.set(hook.name, [...(hookOwners.get(hook.name) ?? []), pluginName]);
    }
  }

  assert.deepEqual(
    [...skillOwners].filter(([, owners]) => owners.length > 1),
    [["directory-design", ["software-engineering", "kotlin-engineering"]]],
  );
  assert.deepEqual([...hookOwners.keys()].sort(),
    ["agent-conduct-context", "generated-edit-guard"]);
  assert.ok([...hookOwners.values()].every(owners => owners.length === 1));
});
