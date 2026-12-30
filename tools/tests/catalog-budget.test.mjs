import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

const root = path.resolve(import.meta.dirname, '../..');
/** @import { Marketplace, PluginManifest, ProfileSelection } from '../source-types.mts' */
/** @type {Marketplace} */
const marketplace = JSON.parse(fs.readFileSync(path.join(root, 'source/adaptable.marketplace.json'), 'utf8'));

test('the catalog keeps a focused plugin set and exposes every authored skill', () => {
  assert.ok(marketplace.plugins.length <= 5, `${marketplace.plugins.length} plugins exceed 5`);
  const authored = fs.readdirSync(path.join(root, 'source/skills'), { withFileTypes: true })
    .filter(entry => entry.isDirectory() && fs.existsSync(path.join(root, 'source/skills', entry.name, 'SKILL.md')))
    .map(entry => entry.name).sort();
  assert.deepEqual(authored, marketplace.skills?.map(skill => skill.name).sort(), 'no hidden discoverable skills');
});

test('Kotlin defaults preserve proof owners without unrelated automation', () => {
  /** @type {ProfileSelection} */
  const profile = JSON.parse(fs.readFileSync(path.join(root, 'source/profiles/kotlin-repo-default.json'), 'utf8'));
  assert.deepEqual(profile.plugins, ['software-engineering', 'kotlin-engineering']);
  /** @type {PluginManifest[]} */
  const selected = profile.plugins.map(name => JSON.parse(fs.readFileSync(path.join(root, `source/plugins/${name}/plugin.json`), 'utf8')));
  const skills = new Set(selected.flatMap(plugin => (plugin.skills ?? []).map(skill => skill.name)));
  for (const name of ['semantic-ratchet', 'tdd', 'portable-scripts', 'kotlin-design-practices', 'kotlin-review', 'negative-capability-proof', 'kotlin-gradle-validation']) {
    assert.ok(skills.has(name), `${name} remains discoverable`);
  }
  const hooks = selected.flatMap(plugin => (plugin.hooks ?? []).map(hook => hook.name));
  for (const name of ['source-graph-valid', 'pkl-evaluate-check', 'api-contracts-context']) {
    assert.ok(!hooks.includes(name), `${name} must not enter the Kotlin default`);
  }
});
