import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { project } from '../project-marketplaces.mjs';
import { evidence } from '../projection/source-graph.mjs';
import { fake, native, pkl, projectPublished, projectXchg, rejectedWith, root, sourceFixture, tree } from './fixtures/projection-source.mjs';
import { required } from './fixtures/required.mjs';
import { validPaths, invalidPaths, wrappedPaths, nonlocalReferences, effectControlReferences } from './fixtures/current-source-paths.mjs';

// The harnesses that `main` publishes, and Pi for the Pkl projector.
const harnesses = /** @type {const} */ (['codex', 'github-copilot', 'pi']);

for (const harness of harnesses) {
  test(`${harness}: local caches cannot enter published bytes or source identity`, native, t => {
    const { dir, repo } = sourceFixture(t);
    const caches = ['.ruff_cache', '.pytest_cache'].map(name =>
      path.join(repo, 'source/skills/python-tooling/assets', name, 'private-probe'));
    for (const cache of caches) {
      fs.mkdirSync(path.dirname(cache), { recursive: true });
      fs.writeFileSync(cache, 'PRIVATE LOCAL CACHE');
    }
    const first = projectPublished({ source: repo, harness, out: path.join(dir, 'first') });
    for (const cache of caches) fs.writeFileSync(cache, 'CHANGED PRIVATE LOCAL CACHE');
    const second = projectPublished({ source: repo, harness, out: path.join(dir, 'second') });
    assert.equal(first.sourceSha, second.sourceSha);
    assert.deepEqual(tree(first.out), tree(second.out));
    assert.ok([...tree(first.out).keys()].every(file =>
      !file.split('/').some(part => ['.ruff_cache', '.pytest_cache'].includes(part))));
  });
}

/**
 * @param {import("node:test").TestContext} t
 * @param {string[]} references
 */
function externalEvidenceFixture(t, references) {
  const fixture = sourceFixture(t);
  for (const relative of references) {
    const file = path.join(fixture.repo, relative);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, 'PRIVATE EXTERNAL EVIDENCE\n', { mode: 0o640 });
  }
  const casesPath = path.join(fixture.repo, 'source/evals/routing/pkl-engineering-workflows.json');
  const payload = JSON.parse(fs.readFileSync(casesPath, 'utf8'));
  payload.cases[0].source.evidenceRefs = [...references, ...nonlocalReferences];
  payload.cases[1].source = { type: 'LOCAL_VALIDATION', capturedAt: '2026-10-13',
    evidenceRefs: ['docs/historical-missing.txt', 'historical-missing.txt'] };
  fs.writeFileSync(casesPath, JSON.stringify(payload));
  // Unreferenced repository files must not enlarge the frozen input.
  fs.symlinkSync('/etc/passwd', path.join(fixture.repo, 'docs/unreferenced-secret'));
  const check = spawnSync(process.execPath, [path.join(root, 'tools/validate-source-graph.mjs'), '--repo', fixture.repo], { encoding: 'utf8' });
  assert.equal(check.status, 0, check.stdout + check.stderr);
  return { ...fixture, references };
}

test('the complete invalid current path matrix rejects before evaluation or publication', native, t => {
  const { dir, repo } = sourceFixture(t);
  const marker = path.join(dir, 'evaluator-invoked');
  const { executable } = fake(t, `
const fs=require('node:fs');
const cp=require('node:child_process');
fs.writeFileSync(${JSON.stringify(marker)}, 'INVOKED');
const r=cp.spawnSync(${JSON.stringify(pkl)},process.argv.slice(2),{encoding:'utf8',maxBuffer:32*1024*1024});
process.stdout.write(r.stdout ?? ''); process.stderr.write(r.stderr ?? ''); process.exitCode=r.status ?? 9;
`);
  fs.writeFileSync(path.join(repo, 'README.md'), 'current evidence\n');
  fs.mkdirSync(path.join(repo, 'docs'), { recursive: true });
  fs.writeFileSync(path.join(repo, 'docs/\nREADME.md'), 'existing newline filename\n');
  const casesPath = path.join(repo, 'source/evals/routing/pkl-engineering-workflows.json');
  const payload = JSON.parse(fs.readFileSync(casesPath, 'utf8'));
  /** @param {string} ref */
  const cite = ref => {
    payload.cases[0].source.evidenceRefs = [ref];
    fs.writeFileSync(casesPath, JSON.stringify(payload));
  };
  // The projector admits evidence through this function before it starts an evaluator, so each path
  // meets the real decision. The whole projector then proves the order of effects for one path of
  // each class.
  cite('README.md');
  assert.ok(evidence(repo, repo).includes('README.md'), 'the nearest legal path must be admitted');
  for (const ref of [...invalidPaths, ...wrappedPaths, ...effectControlReferences, 'docs/\nREADME.md']) {
    cite(ref);
    assert.throws(() => evidence(repo, repo), { message: 'Invalid current evidence' }, JSON.stringify(ref));
  }
  const classes = ['./README.md', '/README.md', 'C:README.md', 'C:\\README.md', '//server/share/README.md',
    'docs\\README.md', 'docs//README.md', 'docs/../README.md', 'docs/README.md/'];
  for (const ref of classes) assert.ok(invalidPaths.includes(ref), ref);
  for (const ref of [...classes, ...wrappedPaths.slice(0, 1), ...effectControlReferences.slice(0, 1), 'docs/\nREADME.md']) {
    cite(ref);
    const out = path.join(dir, 'output');
    assert.throws(() => project({ source: repo, harness: 'pi', out, pkl: executable }),
      rejectedWith('SOURCE_REJECTED'), JSON.stringify(ref));
    assert.equal(fs.existsSync(out), false);
    assert.equal(fs.existsSync(marker), false, `${JSON.stringify(ref)} must not reach the evaluator`);
  }
});

for (const [location, evidencePaths] of /** @type {[string, string[]][]} */ ([
  ['nested', ['docs/projection-evidence.txt', 'tools/projection-evidence.txt', '.github/projection-evidence.txt']],
  ['root', validPaths],
])) {
for (const harness of harnesses) {
  test(`${harness}: ${location} current evidence validates frozen source without entering payloads`, native, t => {
    const { dir, repo, references } = externalEvidenceFixture(t, evidencePaths);
    const result = projectPublished({ source: repo, harness, out: path.join(dir, 'output') });
    assert.equal(result.type, 'PROJECTED');
    const projected = tree(result.out);
    for (const ref of references) assert.equal(projected.has(ref), false, `evidence entered payload: ${ref}`);
    for (const [name, file] of projected) {
      assert.equal(file.bytes.includes(Buffer.from('PRIVATE EXTERNAL EVIDENCE')), false, name);
    }
  });
}

test(`missing ${location} current evidence rejects before evaluation or publication`, t => {
  const { dir, repo, references } = externalEvidenceFixture(t, evidencePaths);
  fs.unlinkSync(path.join(repo, required(references[0], 'evidence path')));
  const out = path.join(dir, 'output');
  assert.throws(() => project({ source: repo, harness: 'pi', out, pkl: '/absent/evaluator' }),
    rejectedWith('SOURCE_REJECTED'));
  assert.throws(() => projectXchg({ source: repo, harness: 'codex', out }), rejectedWith('SOURCE_REJECTED'));
  assert.equal(fs.existsSync(out), false);
});

for (const mutation of ['bytes', 'mode', 'removal']) {
  test(`${location} current evidence ${mutation} mutation rejects the frozen result`, native, t => {
    const { dir, repo, references } = externalEvidenceFixture(t, evidencePaths);
    const target = path.join(repo, required(references[0], 'evidence path'));
    const change = mutation === 'bytes' ? `fs.appendFileSync(target, 'changed');`
      : mutation === 'mode' ? `fs.chmodSync(target, 0o600);`
        : `if(fs.existsSync(target)) fs.unlinkSync(target);`;
    const { executable } = fake(t, `
const fs=require('node:fs');
const cp=require('node:child_process');
const target=${JSON.stringify(target)};
${change}
const r=cp.spawnSync(${JSON.stringify(pkl)},process.argv.slice(2),{encoding:'utf8',maxBuffer:32*1024*1024});
process.stdout.write(r.stdout ?? ''); process.stderr.write(r.stderr ?? ''); process.exitCode=r.status ?? 9;
`);
    const out = path.join(dir, 'output');
    assert.throws(() => project({ source: repo, harness: 'pi', out, pkl: executable }),
      rejectedWith('INPUT_CHANGED'));
    assert.equal(fs.existsSync(out), false);
  });
}
}

test('symbolic source fails closed before publication', t => {
  const { dir, repo } = sourceFixture(t);
  fs.symlinkSync('/etc/passwd', path.join(repo, 'source', 'escape'));
  const out = path.join(dir, 'output');
  assert.throws(() => project({ source: repo, harness: 'pi', out }), rejectedWith('UNSAFE_PATH'));
  assert.throws(() => projectXchg({ source: repo, harness: 'codex', out }), rejectedWith('UNSAFE_PATH'));
  assert.equal(fs.existsSync(path.join(dir, 'output')), false);
});

test('source mutation during evaluation rejects the frozen result', native, t => {
  const { dir, repo } = sourceFixture(t);
  const { executable } = fake(t, `
const fs=require('node:fs');
const cp=require('node:child_process');
fs.appendFileSync(${JSON.stringify(path.join(repo, 'source/skills/python-tooling/SKILL.md'))}, '\\nchanged during evaluation\\n');
const r=cp.spawnSync(${JSON.stringify(pkl)},process.argv.slice(2),{encoding:'utf8',maxBuffer:32*1024*1024});
process.stdout.write(r.stdout ?? ''); process.stderr.write(r.stderr ?? ''); process.exitCode=r.status ?? 9;
`);
  assert.throws(() => project({ source: repo, harness: 'pi', out: path.join(dir, 'output'), pkl: executable }),
    rejectedWith('INPUT_CHANGED'));
  assert.equal(fs.existsSync(path.join(dir, 'output')), false);
});
