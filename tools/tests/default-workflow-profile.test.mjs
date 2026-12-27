import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

const repoRoot = path.resolve(import.meta.dirname, "../..");
const sourceRoot = path.join(repoRoot, "source");

/** @import { PluginManifest, ProfileSelection } from "../source-types.mts" */

/** @param {string} relativePath */
function readJson(relativePath) {
  return JSON.parse(fs.readFileSync(path.join(repoRoot, relativePath), "utf8"));
}

/**
 * @param {string} name
 * @returns {PluginManifest}
 */
function plugin(name) {
  return readJson(`source/plugins/${name}/plugin.json`);
}

/** @param {PluginManifest | undefined} manifest */
function hookNames(manifest) {
  assert.ok(manifest, "the profile must select this plugin");
  return new Set((manifest.hooks ?? []).map((hook) => hook.name));
}

test("kotlin default keeps shared hooks and excludes Kotlin automation", () => {
  /** @type {ProfileSelection & { hookPolicy: { mode: string } }} */
  const profile = readJson("source/profiles/kotlin-repo-default.json");
  const selectedPlugins = new Map(profile.plugins.map((name) => [name, plugin(name)]));

  assert.deepEqual([...selectedPlugins.keys()], [
    "software-engineering",
    "kotlin-engineering",
  ]);

  const baselineHooks = hookNames(selectedPlugins.get("software-engineering"));
  assert.deepEqual([...baselineHooks],
    ["agent-conduct-context", "generated-edit-guard"]);


  assert.ok(!hookNames(selectedPlugins.get("software-engineering")).has("github-actions-await"));

  assert.deepEqual([...hookNames(selectedPlugins.get("kotlin-engineering"))], []);
  assert.deepEqual(selectedPlugins.get("kotlin-engineering")?.instructions, []);
  for (const hookName of ["kotlin-horizontalization-check", "gradle-check-green", "gradle-wrapper-integrity"]) {
    assert.ok(
      fs.existsSync(path.join(sourceRoot, "hooks", `${hookName}.hook.json`)),
      `${hookName} remains available only for explicit composition`,
    );
  }

  assert.equal(fs.existsSync(path.join(sourceRoot, "hooks/software-engineering-context.hook.json")), false);
  assert.equal(profile.hookPolicy.mode, "ADVISORY");
});
