import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { loadCatalog, pluginClosure } from '../catalog.mjs';
import { required } from './fixtures/required.mjs';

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
    assert.deepEqual((plugin.hooks ?? []).filter(ref => ref.name.endsWith('-context')).map(ref => ref.name),
      always ? ['agent-conduct-context'] : [], plugin.name);
  }
});

/** @param {string} name */
const hookDefinition = name => required(catalog.definitions.get(`HOOK/${name}`), `hook ${name}`);
const conduct = hookDefinition('agent-conduct-context');
const conductHandler = JSON.parse(fs.readFileSync(path.join(root, 'source', conduct.path), 'utf8'))
  .hooks.SessionStart[0].hooks[0];
/** @param {string} name */
const instructionText = name => fs.readFileSync(path.join(root, 'source/instructions', `${name}.md`), 'utf8').trim();

// Room kept for personal instructions: about twice a short personal file.
const PERSONAL_RESERVE_CHARS = 2_500;
// Codex saves a longer hook message to a file and gives the model a head-and-tail preview.
// No hook sets another threshold, so the documented default applies.
const CODEX_DEFAULT_CONTEXT_TOKENS = 2_500;
// Token cost is a review choice, not a gate: the always-on text may grow until the reserve no longer fits.
// The documented cap on one delivered context string for each host that runs this command hook.
// Pi and Amp load the same text in process (see the conformance test) and document no cap.
/** @type {{ host: string, unit: string, limit: number, measure: (text: string) => number, source: string }[]} */
const hostCaps = [
  { host: 'Claude Code', unit: 'characters', limit: 10_000, measure: text => text.length,
    source: 'https://code.claude.com/docs/en/hooks#json-output' },
  { host: 'Codex', unit: 'approximate tokens (UTF-8 bytes / 4)', limit: CODEX_DEFAULT_CONTEXT_TOKENS,
    measure: text => Math.ceil(Buffer.byteLength(text, 'utf8') / 4),
    source: 'https://developers.openai.com/codex/hooks, section "Large hook output"' },
  { host: 'GitHub Copilot', unit: 'bytes', limit: 10 * 1024 * 1024, measure: text => Buffer.byteLength(text, 'utf8'),
    source: 'https://docs.github.com/en/copilot/reference/hooks-reference#sessionstart' },
];

/** @param {string} userInstructions */
function runConductHook(userInstructions) {
  const result = spawnSync('bash', ['-c', conductHandler.command], {
    cwd: path.join(root, 'source'),
    env: { ...process.env, PLUGIN_ROOT: path.join(root, 'source'), SLOPSENTRAL_USER_INSTRUCTIONS: userInstructions },
    input: JSON.stringify({ hook_event_name: 'SessionStart', source: 'startup', session_id: 'always-on-policy-test' }), encoding: 'utf8',
  });
  assert.equal(result.status, 0, result.stderr);
  return JSON.parse(result.stdout);
}

// A synthetic personal file of exactly `chars` characters, outside the repository.
/** @param {number} chars */
function personalInstructions(chars) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'slopsentral-personal-'));
  const line = '- Merge personal pull requests once checks pass; never force-push.\n';
  const file = path.join(directory, 'instructions.md');
  fs.writeFileSync(file, line.repeat(Math.ceil(chars / line.length)).slice(0, chars - 1) + '.');
  return file;
}

test(`always-on instructions and a ${PERSONAL_RESERVE_CHARS}-character personal reserve fit every host's context cap`, () => {
  const personal = personalInstructions(PERSONAL_RESERVE_CHARS);
  const output = runConductHook(personal);
  assert.equal(output.systemMessage, undefined,
    `CONTEXT_OVER_HOST_CAP: the hook dropped the personal reserve: ${output.systemMessage}`);
  const context = output.hookSpecificOutput.additionalContext;
  assert.ok(context.endsWith(fs.readFileSync(personal, 'utf8').trim()), 'the personal reserve must be delivered');
  for (const { host, unit, limit, measure, source } of hostCaps) {
    assert.ok(Number.isInteger(limit), `${host} cap must be declared`);
    const size = measure(context);
    assert.ok(size <= limit, `CONTEXT_OVER_HOST_CAP: ${host} receives ${size} ${unit}, over its cap of ${limit} (${source}). ` +
      'Shorten the always-on instructions or justify a smaller PERSONAL_RESERVE_CHARS.');
  }
});

test('the agent conduct hook injects every always-on instruction', () => {
  assert.deepEqual(conduct.dependsOn?.map(ref => ref.name), alwaysOn);
  const context = runConductHook(path.join(os.tmpdir(), 'slopsentral-absent-user-instructions.md'))
    .hookSpecificOutput.additionalContext;
  assert.equal(context, alwaysOn.map(name => instructionText(name)).join('\n\n'));
});

test('oversized personal instructions are skipped whole with a named warning, never truncated', () => {
  const output = runConductHook(personalInstructions(8_000));
  assert.match(output.systemMessage, /were not delivered: CONTEXT_OVER_LIMIT/);
  const context = output.hookSpecificOutput.additionalContext;
  assert.equal(context, alwaysOn.map(name => instructionText(name)).join('\n\n'));
  assert.ok(context.length <= required(hostCaps[0], 'Claude Code cap').limit);
});

// Uncomposed context hooks remain usable as explicit standalone primitives.
for (const [name, instruction] of Object.entries({ 'api-contracts-context': 'api-contract-design',
  'kotlin-engineering-context': 'kotlin-engineering' })) {
test(`standalone ${name} preserves the complete output contract`, () => {
  const metadata = hookDefinition(name);
  assert.deepEqual(metadata.dependsOn?.map(ref => ref.name), [instruction]);
  const config = JSON.parse(fs.readFileSync(path.join(root, 'source', metadata.path), 'utf8'));
  const command = config.hooks.SessionStart[0].hooks[0].command;
  const result = spawnSync('bash', ['-c', command], {
    cwd: path.join(root, 'source'), env: { ...process.env, PLUGIN_ROOT: path.join(root, 'source') },
    input: JSON.stringify({ hook_event_name: 'SessionStart', source: 'startup', session_id: 'standalone-policy-test' }), encoding: 'utf8',
  });
  assert.equal(result.status, 0, result.stderr);
  const output = JSON.parse(result.stdout);
  assert.ok(output.hookSpecificOutput.additionalContext.includes(
    fs.readFileSync(path.join(root, 'source/instructions', `${instruction}.md`), 'utf8').trim()));
  assert.ok(catalog.plugins.every(plugin => !plugin.hooks?.some(ref => ref.name === name)));
});
}
