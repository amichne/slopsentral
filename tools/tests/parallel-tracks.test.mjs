import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { wave } from '../../source/skills/parallel-tracks/scripts/wave.mjs';
import { pluginPromptNames, pluginSkillNames } from './fixtures/composed-skills.mjs';

const script = fileURLToPath(new URL('../../source/skills/parallel-tracks/scripts/wave.mjs', import.meta.url));
const reader = { id: 'reader', role: 'impact-scout', result: 'Identify the consumer', target: 'v1',
  write: [], resources: [], check: 'Locate the first call' };
const writer = { id: 'writer', role: 'slice-owner', result: 'Update importer', target: 'candidate',
  write: ['src/import', 'test/import'], resources: ['install-A'], check: 'Verify upgrade' };
const plan = { base: 'abc', decision: 'Keep old clients working', reserved: ['schema'], tracks: [reader, writer] };
const source = { id: 'reader', base: plan.base, target: 'v1', changed: [], status: 'passed', evidence: 'client.js load()' };
const checked = { id: 'writer', base: plan.base, target: 'candidate', changed: ['src/import/a.js'],
  status: 'passed', evidence: 'Upgrade from v1 passed' };

test('software engineering owns one orchestration skill and three named roles', () => {
  assert.ok(pluginSkillNames('software-engineering').includes('parallel-tracks'));
  assert.deepEqual(pluginPromptNames('software-engineering'), [
    'slopsentral-impact-scout', 'slopsentral-proof-reviewer', 'slopsentral-slice-owner',
  ]);
});

test('the parent receives one result per ID in plan order with stale or missing evidence open', () => {
  const done = wave(plan, [checked, source]);
  assert.equal(done.open, false);
  assert.match(done.text, /client.js load\(\).*Upgrade from v1 passed/s);
  assert.match(wave(plan, [checked]).text, /Open tracks — reader/);
  for (const delta of [{ base: 'older' }, { target: 'preview' },
    ...['failed', 'skipped', 'not run', 'blocked'].map(status => ({ status }))]) {
    assert.equal(wave(plan, [source, { ...checked, ...delta }]).open, true);
  }
  assert.throws(() => wave(plan, [source, source]), /duplicate report/);
  assert.throws(() => wave(plan, [{ ...checked, id: 'old' }]), /Unknown/);
  assert.throws(() => wave(plan, [{ ...source, evidence: '' }]), /Incomplete report/);
});

test('reject shared resources, parent paths and overlapping writer grants in either order', () => {
  const sibling = { ...writer, id: 'other', write: ['src/importer'], resources: ['install-B'] };
  const pair = track => wave({ ...plan, tracks: [writer, track] });
  assert.equal(pair(sibling).open, true);
  assert.throws(() => pair({ ...sibling, resources: writer.resources }), /Shared exclusive/);
  for (const file of ['schema/model', 'src', 'src/import', 'src/import/a.js', 'SRC/IMPORT']) {
    assert.throws(() => pair({ ...sibling, write: [file] }), /Overlap/);
    assert.throws(() => wave({ ...plan, tracks: [{ ...sibling, write: [file] }, writer] }), /Overlap/);
  }
  assert.throws(() => wave({ ...plan, reserved: ['caf\u00e9', 'cafe\u0301/x'] }), /Overlap/);
  assert.throws(() => pair(writer), /duplicate track/);
});

test('reserved parent resources stay out of worker hands and appear in the brief', () => {
  assert.throws(() => wave({ ...plan, reservedResources: writer.resources }), /Shared exclusive/);
  assert.throws(() => wave({ ...plan, reservedResources: 'install-B' }), /reservedResources/);
  const brief = wave({ ...plan, reservedResources: ['install-B'] });
  assert.match(brief.text, /Parent resources .*install-B/);
});

test('readers can overlap but never gain a write grant from a role or a returned path', () => {
  const review = { ...reader, id: 'review', role: 'proof-reviewer' };
  assert.equal(wave({ ...plan, tracks: [reader, review] }).open, true);
  for (const role of [reader, review]) {
    assert.throws(() => wave({ ...plan, tracks: [{ ...role, write: ['a'] }] }), /Invalid write/);
  }
  assert.throws(() => wave(plan, [{ ...source, changed: ['a'] }]), /Outside grant/);
  assert.throws(() => wave({ ...plan, tracks: [{ ...writer, write: [] }] }), /Invalid write/);
});

test('literal path boundaries hold for both plans and reports', () => {
  for (const file of ['/tmp/file', '../a', 'src/*', '.git/index', 'src/import/../a', './x', 'a//b']) {
    assert.throws(() => wave({ ...plan, reserved: [file] }), /literal/);
    assert.throws(() => wave(plan, [{ ...checked, changed: [file] }]), /literal/);
  }
  for (const file of ['src/importer/a.js', 'src/Import/a.js', 'schema/model']) {
    assert.throws(() => wave(plan, [{ ...checked, changed: [file] }]), /Outside grant/);
  }
});

test('command distinguishes planning, open reports, complete reports and invalid inputs', t => {
  const cwd = fs.mkdtempSync(path.join(os.tmpdir(), 'wave-'));
  t.after(() => fs.rmSync(cwd, { recursive: true, force: true }));
  function run(...inputs) {
    const args = inputs.map((input, i) => {
      const name = 'input-' + i + '.json';
      fs.writeFileSync(path.join(cwd, name), JSON.stringify(input));
      return name;
    });
    return spawnSync(process.execPath, [script, ...args], { cwd, encoding: 'utf8' });
  }
  assert.equal(run(plan).status, 0);
  assert.equal(run(plan, source).status, 1);
  assert.equal(run(plan, source, checked).status, 0);
  assert.equal(run(plan, source, source).status, 2);
});

test('a parent can import the checker from stdin without starting the CLI', () => {
  const result = spawnSync(process.execPath, ['--input-type=module', '-'], {
    input: "import { wave } from './source/skills/parallel-tracks/scripts/wave.mjs';",
    cwd: path.resolve(import.meta.dirname, '../..'),
    encoding: 'utf8',
  });
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout, '');
});
