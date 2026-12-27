import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

const repoRoot = path.resolve(import.meta.dirname, "../..");

/** @import { Marketplace } from "../source-types.mts" */

/** @param {string} relativePath */
function readJson(relativePath) {
  return JSON.parse(fs.readFileSync(path.join(repoRoot, relativePath), "utf8"));
}

/** @type {Marketplace} */
const marketplace = readJson("source/adaptable.marketplace.json");
/** @type {Map<string, string[]>} */
const owners = new Map();
const pluginNames = fs
  .readdirSync(path.join(repoRoot, "source/plugins"), { withFileTypes: true })
  .filter((entry) => entry.isDirectory())
  .map((entry) => entry.name);
for (const pluginName of pluginNames) {
  const manifestPath = `source/plugins/${pluginName}/plugin.json`;
  if (!fs.existsSync(path.join(repoRoot, manifestPath))) continue;
  for (const hook of readJson(manifestPath).hooks ?? []) {
    const hookOwners = owners.get(hook.name) ?? [];
    hookOwners.push(pluginName);
    owners.set(hook.name, hookOwners);
  }
}

test("every authored hook has a canonical marketplace identity", () => {
  const hookNames = fs.readdirSync(path.join(repoRoot, "source/hooks"))
    .filter((name) => name.endsWith(".hook.json"))
    .map((name) => name.slice(0, -".hook.json".length));

  for (const hookName of hookNames) {
    const refs = (marketplace.hooks ?? []).filter(ref => ref.name === hookName);
    assert.equal(refs.length, 1, `${hookName} must have one canonical reference`);
    assert.equal(refs[0]?.path, `hooks/${hookName}.hook.json`);
  }
});

test("policy hooks remain canonical without automatic selection by shipped plugins", () => {
  assert.equal(owners.has("source-graph-valid"), false);
  assert.deepEqual(readJson("source/hooks/source-graph-valid.hook.json").dependsOn ?? [], []);
  for (const name of ["pkl-evaluate-check", "pkl-format-check", "pkl-test-check"]) {
    assert.equal(owners.has(name), false, `${name} must stay explicitly unselected`);
  }
});
