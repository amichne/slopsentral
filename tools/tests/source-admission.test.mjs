// What a projection admits from the source repository, and what never reaches a published tree.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { evidence } from '../projection/source-graph.mjs';
import { effectControlReferences, invalidPaths, nonlocalReferences, validPaths, wrappedPaths } from './fixtures/current-source-paths.mjs';
import { projectXchg, rejectedWith, root, sourceFixture, temporary, tree } from './fixtures/projection-source.mjs';
import { required } from './fixtures/required.mjs';

// The harnesses that `main` publishes, and the one that a release packages.
const harnesses = /** @type {const} */ (['codex', 'github-copilot', 'pi']);
const cases = 'source/evals/routing/pkl-engineering-workflows.json';
const validator = path.join(root, 'tools/validate-source-graph.mjs');

/**
 * An xchg that records its start, so a test can prove that a rejection comes before it.
 * @param {import("node:test").TestContext} t
 */
function recordedXchg(t) {
  const home = temporary(t);
  const marker = path.join(home, 'started');
  fs.writeFileSync(path.join(home, 'launch.py'), `open(${JSON.stringify(marker)}, 'w').close()\nprint('{"findings": []}')\n`);
  return { marker, env: { ...process.env, XCHG_HOME: home } };
}

for (const harness of harnesses) {
  test(`${harness}: local caches cannot enter published bytes or source identity`, t => {
    const { dir, repo } = sourceFixture(t);
    const caches = ['.ruff_cache', '.pytest_cache'].map(name =>
      path.join(repo, 'source/skills/python-tooling/assets', name, 'private-probe'));
    for (const cache of caches) {
      fs.mkdirSync(path.dirname(cache), { recursive: true });
      fs.writeFileSync(cache, 'PRIVATE LOCAL CACHE');
    }
    const first = projectXchg({ source: repo, harness, out: path.join(dir, 'first') });
    for (const cache of caches) fs.writeFileSync(cache, 'CHANGED PRIVATE LOCAL CACHE');
    const second = projectXchg({ source: repo, harness, out: path.join(dir, 'second') });
    assert.equal(first.sourceSha, second.sourceSha);
    assert.deepEqual(tree(first.out), tree(second.out));
    assert.ok([...tree(first.out).keys()].every(file =>
      !file.split('/').some(part => ['.ruff_cache', '.pytest_cache'].includes(part))));
  });
}

test('the complete invalid current path matrix is rejected before xchg starts', t => {
  const { dir, repo } = sourceFixture(t);
  const { marker, env } = recordedXchg(t);
  fs.writeFileSync(path.join(repo, 'README.md'), 'current evidence\n');
  fs.mkdirSync(path.join(repo, 'docs'), { recursive: true });
  fs.writeFileSync(path.join(repo, 'docs/\nREADME.md'), 'existing newline filename\n');
  const payload = JSON.parse(fs.readFileSync(path.join(repo, cases), 'utf8'));
  /** @param {string} ref */
  const cite = ref => {
    payload.cases[0].source.evidenceRefs = [ref];
    fs.writeFileSync(path.join(repo, cases), JSON.stringify(payload));
  };
  // The command admits evidence through this function, so each path meets the real decision.
  // The whole command then proves the order of effects for one path of each class.
  cite('README.md');
  assert.ok(evidence(repo, repo).includes('README.md'), 'the nearest legal path must be admitted');
  projectXchg({ source: repo, harness: 'pi', out: path.join(dir, 'admitted') });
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
    assert.throws(() => projectXchg({ source: repo, harness: 'pi', out, env }), rejectedWith('SOURCE_REJECTED'), JSON.stringify(ref));
    assert.equal(fs.existsSync(out), false);
    assert.equal(fs.existsSync(marker), false, `${JSON.stringify(ref)} must not reach xchg`);
  }
});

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
  const casesPath = path.join(fixture.repo, cases);
  const payload = JSON.parse(fs.readFileSync(casesPath, 'utf8'));
  payload.cases[0].source.evidenceRefs = [...references, ...nonlocalReferences];
  payload.cases[1].source = { type: 'LOCAL_VALIDATION', capturedAt: '2026-10-13',
    evidenceRefs: ['docs/historical-missing.txt', 'historical-missing.txt'] };
  fs.writeFileSync(casesPath, JSON.stringify(payload));
  // Unreferenced repository files must not enlarge the frozen input.
  fs.symlinkSync('/etc/passwd', path.join(fixture.repo, 'docs/unreferenced-secret'));
  const check = spawnSync(process.execPath, [validator, '--repo', fixture.repo], { encoding: 'utf8' });
  assert.equal(check.status, 0, check.stdout + check.stderr);
  return fixture;
}

for (const [location, references] of /** @type {[string, string[]][]} */ ([
  ['nested', ['docs/projection-evidence.txt', 'tools/projection-evidence.txt', '.github/projection-evidence.txt']],
  ['root', validPaths],
])) {
  for (const harness of harnesses) {
    test(`${harness}: ${location} current evidence validates frozen source without entering payloads`, t => {
      const { dir, repo } = externalEvidenceFixture(t, references);
      const projected = tree(projectXchg({ source: repo, harness, out: path.join(dir, 'output') }).out);
      for (const ref of references) assert.equal(projected.has(ref), false, `evidence entered payload: ${ref}`);
      for (const [name, file] of projected)
        assert.equal(file.bytes.includes(Buffer.from('PRIVATE EXTERNAL EVIDENCE')), false, name);
    });
  }

  test(`missing ${location} current evidence is rejected before xchg starts`, t => {
    const { dir, repo } = externalEvidenceFixture(t, references);
    const { marker, env } = recordedXchg(t);
    fs.unlinkSync(path.join(repo, required(references[0], 'evidence path')));
    const out = path.join(dir, 'output');
    for (const harness of harnesses)
      assert.throws(() => projectXchg({ source: repo, harness, out, env }), rejectedWith('SOURCE_REJECTED'));
    assert.deepEqual([out, marker].filter(file => fs.existsSync(file)), []);
  });
}

test('a symbolic link in the source is rejected before xchg starts', t => {
  const { dir, repo } = sourceFixture(t);
  const { marker, env } = recordedXchg(t);
  fs.symlinkSync('/etc/passwd', path.join(repo, 'source', 'escape'));
  const out = path.join(dir, 'output');
  assert.throws(() => projectXchg({ source: repo, harness: 'pi', out, env }), rejectedWith('UNSAFE_PATH'));
  assert.deepEqual([out, marker].filter(file => fs.existsSync(file)), []);
});

test('the validator rejects an ambiguous agent header before a host can inherit tools', t => {
  const { repo } = sourceFixture(t);
  const file = path.join(repo, 'source/agents/impact-scout.agent.md');
  const original = fs.readFileSync(file, 'utf8');
  /** @type {readonly (readonly [string, RegExp])[]} */
  const ambiguous = [
    ['"delegation"', /invalid agent frontmatter/],
    ['delegaton', /invalid agent frontmatter/],
    ['delegation: writer\ndelegation', /invalid agent frontmatter/],
    // Some hosts end the frontmatter at any line that starts with a fence, which would hide the role below it.
    ['---note: value\ndelegation', /impact-scout\.agent\.md: frontmatter: UNREADABLE: the closing line must be exactly `---`/],
  ];
  for (const [key, reason] of ambiguous) {
    fs.writeFileSync(file, original.replace('delegation:', key + ':'));
    const check = spawnSync(process.execPath, [validator, '--repo', repo], { encoding: 'utf8' });
    assert.equal(check.status, 1, key);
    assert.match(check.stdout + check.stderr, reason);
  }
});
