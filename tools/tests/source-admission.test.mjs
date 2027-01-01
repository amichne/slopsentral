// What a projection admits from the source repository, and what never reaches a published tree.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { projectXchg, rejectedWith, root, sourceFixture, temporary, tree } from './fixtures/projection-source.mjs';

// The harnesses that `main` publishes, and the one that a release packages.
const harnesses = /** @type {const} */ (['codex', 'github-copilot', 'pi']);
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
