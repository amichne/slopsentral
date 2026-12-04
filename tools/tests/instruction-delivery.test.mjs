import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { loadCatalog, pluginClosure } from '../catalog.mjs';

const root = path.resolve(import.meta.dirname, '../..');
const catalog = loadCatalog(root);
// Agent conduct and type-driven design are the always-on instructions; procedures stay in skills.
const alwaysOn = ['agent-conduct', 'type-driven-design'];
test('only Software Engineering injects always-on instruction context, and only the always-on set', () => {
  for (const plugin of catalog.plugins) {
    const closure = pluginClosure(catalog, plugin).refs;
    const always = plugin.name === 'software-engineering';
    assert.deepEqual([...closure.keys()].filter(ref => ref.startsWith('INSTRUCTION/')).sort(),
      always ? alwaysOn.map(name => `INSTRUCTION/${name}`) : [], plugin.name);
    assert.deepEqual(plugin.hooks.filter(ref => ref.name.endsWith('-context')).map(ref => ref.name),
      always ? ['agent-conduct-context'] : [], plugin.name);
  }
});

test('always-on instructions stay within the shared context budget', () => {
  for (const name of alwaysOn) {
    const bytes = fs.statSync(path.join(root, 'source/instructions', `${name}.md`)).size;
    assert.ok(bytes <= 4096, `${name} must stay compact; found ${bytes} bytes`);
  }
  const total = alwaysOn.reduce((sum, name) =>
    sum + fs.statSync(path.join(root, 'source/instructions', `${name}.md`)).size, 0);
  assert.ok(total <= 6144, `always-on instructions must leave room for user instructions; found ${total} bytes`);
});

test('the agent conduct hook injects every always-on instruction', () => {
  const metadata = catalog.definitions.get('HOOK/agent-conduct-context');
  assert.deepEqual(metadata.dependsOn.map(ref => ref.name), alwaysOn);
  const config = JSON.parse(fs.readFileSync(path.join(root, 'source', metadata.path)));
  const command = config.hooks.SessionStart[0].hooks[0].command;
  const result = spawnSync('bash', ['-c', command], {
    cwd: path.join(root, 'source'),
    env: { ...process.env, PLUGIN_ROOT: path.join(root, 'source'), SLOPSENTRAL_USER_INSTRUCTIONS: path.join(os.tmpdir(), 'slopsentral-absent-user-instructions.md') },
    input: JSON.stringify({ hook_event_name: 'SessionStart', source: 'startup', session_id: 'always-on-policy-test' }), encoding: 'utf8',
  });
  assert.equal(result.status, 0, result.stderr);
  const context = JSON.parse(result.stdout).hookSpecificOutput.additionalContext;
  for (const name of alwaysOn) {
    assert.ok(context.includes(fs.readFileSync(path.join(root, 'source/instructions', `${name}.md`), 'utf8').trim()), name);
  }
});

// Uncomposed context hooks remain usable as explicit standalone primitives.
for (const [name, instruction] of [['api-contracts-context', 'api-contract-design'],
  ['kotlin-engineering-context', 'kotlin-engineering']]) {
test(`standalone ${name} preserves the complete output contract`, () => {
  const metadata = catalog.definitions.get(`HOOK/${name}`);
  assert.deepEqual(metadata.dependsOn.map(ref => ref.name), [instruction]);
  const config = JSON.parse(fs.readFileSync(path.join(root, 'source', metadata.path)));
  const command = config.hooks.SessionStart[0].hooks[0].command;
  const result = spawnSync('bash', ['-c', command], {
    cwd: path.join(root, 'source'), env: { ...process.env, PLUGIN_ROOT: path.join(root, 'source') },
    input: JSON.stringify({ hook_event_name: 'SessionStart', source: 'startup', session_id: 'standalone-policy-test' }), encoding: 'utf8',
  });
  assert.equal(result.status, 0, result.stderr);
  const output = JSON.parse(result.stdout);
  assert.ok(output.hookSpecificOutput.additionalContext.includes(
    fs.readFileSync(path.join(root, 'source/instructions', `${instruction}.md`), 'utf8').trim()));
  assert.ok(catalog.plugins.every(plugin => !plugin.hooks.some(ref => ref.name === name)));
});
}
