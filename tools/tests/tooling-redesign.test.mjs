import assert from 'node:assert/strict';
import path from 'node:path';
import test from 'node:test';
import { loadCatalog, pluginClosure, auditProfileComposition } from '../catalog.mjs';
import { required } from './fixtures/required.mjs';

const catalog = loadCatalog(path.resolve(import.meta.dirname, '../..'));
/** @param {string} name */
const plugin = name => required(catalog.plugins.find(p => p.name === name), `plugin ${name}`);
/** @param {string} name */
const closure = name => pluginClosure(catalog, plugin(name));
const sourceGraphHook = required(catalog.marketplace.hooks?.find(ref => ref.name === 'source-graph-valid'),
  'hook source-graph-valid');
test('developer tooling consolidates explicit authoring without automatic effects', () => {
  const tooling = closure('developer-tooling');
  assert.deepEqual(tooling.findings, []);
  assert.ok([...tooling.refs.values()].every(ref => ['SKILL', 'AGENT'].includes(ref.type)));
  for (const name of ['cli-creator', 'plugin-composition-authoring', 'personal-setup-management',
    'openapi-contract-authoring', 'pkl-engineering']) {
    assert.ok(tooling.refs.has(`SKILL/${name}`));
  }
  for (const name of ['schema-type-enforcer', 'openapi-contract-rater']) assert.ok(tooling.refs.has(`AGENT/${name}`));
  assert.ok(!('codexMcpServers' in plugin('developer-tooling')));
  for (const name of ['personal-setup', 'personal-configuration', 'api-contracts', 'pkl-workflows']) {
    assert.equal(catalog.plugins.some(plugin => plugin.name === name), false);
  }
});
test('source automation keeps a standalone identity without an authoring dependency', () => {
  const definition = required(catalog.definitions.get('HOOK/source-graph-valid'), 'hook definition');
  assert.deepEqual(definition.dependsOn ?? [], []);
  for (const plugin of catalog.plugins) {
    assert.equal(pluginClosure(catalog, plugin).refs.has('HOOK/source-graph-valid'), false);
  }
});
test('profiles preserve shared skills and reject duplicate hook execution', () => {
  for (const name of ['developer-tooling-default', 'personal-configuration-default']) {
    const profile = required(catalog.profiles.find(profile => profile.name === name), `profile ${name}`);
    assert.deepEqual(auditProfileComposition(catalog, profile), []);
  }
  const fixture = {
    ...catalog,
    plugins: catalog.plugins.map(plugin => ['software-engineering', 'developer-tooling'].includes(plugin.name)
      ? { ...plugin, hooks: [...plugin.hooks ?? [], sourceGraphHook] } : plugin),
  };
  const selected = { name: 'duplicate-hook-fixture', plugins: ['software-engineering', 'developer-tooling'] };
  assert.match(auditProfileComposition(fixture, selected).join('\n'), /HOOK\/source-graph-valid multiple times/);
  assert.deepEqual(auditProfileComposition(catalog, selected), []);
});
