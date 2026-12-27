import assert from 'node:assert/strict';
import path from 'node:path';
import test from 'node:test';
import { auditCatalog, loadCatalog, pluginClosure } from '../catalog.mjs';
import { required } from './fixtures/required.mjs';
import { checkProofExamples } from '../../source/skills/semantic-ratchet/scripts/check-proof-examples.mjs';

const root = path.resolve(import.meta.dirname, '../..');
const catalog = loadCatalog(root);
/** @param {string} name */
const plugin = name => required(catalog.plugins.find(entry => entry.name === name), `plugin ${name}`);
/** @param {string} name */
const selection = name => required(catalog.profiles.find(entry => entry.name === name), `profile ${name}`);

test('Software Engineering supplies design and proof procedures alongside the session principles', () => {
  const closure = pluginClosure(catalog, plugin('software-engineering')).refs;
  assert.ok(closure.has('SKILL/type-driven-design'));
  assert.ok(closure.has('SKILL/semantic-ratchet'));
  // Always-on instructions carry conduct and design principles; procedures stay in skills.
  assert.deepEqual([...closure.keys()].filter(ref => ref.startsWith('INSTRUCTION/')).sort(),
    ['INSTRUCTION/agent-conduct', 'INSTRUCTION/type-driven-design']);
  assert.deepEqual(auditCatalog(catalog), []);
});

test('code profiles include proof-preservation capability and only the agent conduct context hook', () => {
  for (const name of ['local-development-default', 'kotlin-repo-default',
    'intellij-plugin-default', 'agent-authoring-default']) {
    const profile = selection(name);
    assert.ok(profile.plugins.includes('software-engineering'), name);
    const closures = profile.plugins.map(name => pluginClosure(catalog, plugin(name)).refs);
    assert.ok(closures.some(refs => refs.has('SKILL/type-driven-design')), name);
    assert.ok(closures.some(refs => refs.has('SKILL/semantic-ratchet')));
    const contexts = new Set(closures.flatMap(refs => [...refs.keys()].filter(ref => /^HOOK\/.*-context$/.test(ref))));
    assert.deepEqual([...contexts], ['HOOK/agent-conduct-context'], name);
  }
  assert.equal(selection('documentation-default').plugins.includes('software-engineering'), false);
});

test('bundled contracts reject illegal payloads', async () => {
  const evidence = await checkProofExamples({ contractsOnly: true });
  assert.equal(evidence.type, 'PROOF_EXAMPLES_CHECKED');
  assert.equal(evidence.mode, 'CONTRACTS_ONLY');
  assert.ok(evidence.schema_cases > 0);
  assert.deepEqual(evidence.kotlin, { type: 'NOT_RUN', reason: 'CONTRACTS_ONLY' });
});
