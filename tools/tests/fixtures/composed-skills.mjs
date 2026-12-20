// Expected discovery identities come from authored composition, not projected output.
import assert from 'node:assert/strict';
import path from 'node:path';
import { loadCatalog, pluginClosure } from '../../catalog.mjs';

const catalog = loadCatalog(path.resolve(import.meta.dirname, '../../..'));

function pluginNames(name, kind) {
  const plugin = catalog.plugins.find(plugin => plugin.name === name);
  assert.ok(plugin, `Missing authored plugin: ${name}`);
  const closure = pluginClosure(catalog, plugin);
  assert.deepEqual(closure.findings, []);
  return [...closure.refs.values()].filter(ref => ref.type === kind).map(ref => ref.name).sort();
}

export const pluginSkillNames = name => pluginNames(name, 'SKILL');
export const pluginPromptNames = name => pluginNames(name, 'AGENT').map(agent => 'slopsentral-' + agent);

export function composedSkillNames() {
  return [...new Set(catalog.plugins.flatMap(plugin => pluginSkillNames(plugin.name)))].sort();
}

export function composedPromptNames() {
  return catalog.plugins.flatMap(plugin => pluginPromptNames(plugin.name)).sort();
}
