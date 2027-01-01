// The tree of every host holds the authored bytes and modes, and its lock names every plugin file.
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { loadCatalog, pluginClosure } from '../catalog.mjs';
import { catalogs, projectXchg, root, temporary, tree } from './fixtures/projection-source.mjs';
import { named, required } from './fixtures/required.mjs';

/** @typedef {import('./fixtures/projection-source.mjs').Harness} Harness */
const harnesses = /** @type {Harness[]} */ (Object.keys(catalogs));
const caches = new Set(['__pycache__', '.ruff_cache', '.pytest_cache', 'build', 'dist', 'target']);
/**
 * @param {ReturnType<typeof tree>} files
 * @param {string} name
 */
const text = (files, name) => required(files.get(name), name).bytes.toString('utf8');

for (const harness of harnesses) {
  test(`${harness}: complete deterministic projection with the source bytes, modes, and digests`, t => {
    const dir = temporary(t);
    const first = projectXchg({ source: root, harness, out: path.join(dir, 'first') });
    const second = projectXchg({ source: root, harness, out: path.join(dir, 'second') });
    const files = tree(first.out);
    assert.deepEqual(files, tree(second.out), 'repeated projections must be byte and mode identical');
    const catalog = loadCatalog(root);
    const directory = catalogs[harness];
    /** @type {{ plugins: { name: string }[] }} */
    const market = JSON.parse(text(files, `${directory}/marketplace.json`));
    assert.deepEqual(market.plugins.map(p => p.name), catalog.marketplace.plugins.map(p => p.name));
    /** @type {{ plugins: { name: string, path: string, files: Record<string, string> }[] }} */
    const lock = JSON.parse(text(files, `${directory}/xchg-lock.json`));
    for (const plugin of catalog.plugins) {
      const bundle = named(lock.plugins, plugin.name).path;
      for (const ref of pluginClosure(catalog, plugin).refs.values()) {
        if (ref.type !== 'SKILL') continue;
        for (const [name, file] of tree(path.join(root, 'source', ref.path))) {
          if (name.endsWith('.pyc') || name.split('/').some(part => caches.has(part))) continue;
          assert.deepEqual(files.get(`${bundle}/skills/${ref.name}/${name}`), file, name);
        }
      }
    }
    const locked = new Set([`${directory}/marketplace.json`, `${directory}/xchg-lock.json`,
      // Pi installs one package that selects the resources of every plugin.
      ...(harness === 'pi' ? [`${directory}/package.json`] : [])]);
    for (const plugin of lock.plugins) for (const [name, digest] of Object.entries(plugin.files)) {
      const file = required(files.get(`${plugin.path}/${name}`), name);
      locked.add(`${plugin.path}/${name}`);
      assert.equal(digest, 'sha256:' + crypto.createHash('sha256').update(file.bytes).digest('hex'), name);
    }
    assert.deepEqual([...files.keys()].filter(name => !locked.has(name)), [], 'the lock must hold every plugin file');
    assert.equal([...files.keys()].some(name => path.basename(name) === 'marketplace-lock.json'), false);
  });
}

test('one of two competing writers publishes, and the tree of the winner is whole', async t => {
  const dir = temporary(t);
  const out = path.join(dir, 'out');
  /** @type {() => Promise<number | null>} */
  const write = () => new Promise((resolve, reject) => {
    const child = spawn('python3', ['tools/xchg_project.py', '--source', root, '--harness', 'codex', '--out', out],
      { cwd: root, stdio: 'ignore' });
    child.on('error', reject);
    child.on('close', resolve);
  });
  assert.deepEqual((await Promise.all([write(), write()])).sort(), [0, 1]);
  assert.deepEqual(tree(out), tree(projectXchg({ source: root, harness: 'codex', out: path.join(dir, 'alone') }).out));
  assert.deepEqual(fs.readdirSync(dir).sort(), ['alone', 'out'], 'no writer leaves a part of a tree');
});

test('codex: a delegated role is an instruction file and a TOML profile without apps', t => {
  const files = tree(projectXchg({ source: root, harness: 'codex', out: path.join(temporary(t), 'out') }).out);
  for (const role of ['delivery-steward', 'impact-scout', 'proof-reviewer', 'slice-owner']) {
    const base = `.agents/plugins/software-engineering/agents/${role}.agent`;
    const source = fs.readFileSync(path.join(root, 'source/agents', role + '.agent.md'), 'utf8');
    // pi-subagents scans .agents recursively. A second profile here would
    // shadow the installed Pi child with an unrestricted project agent.
    const reference = text(files, base + '.md');
    assert.doesNotMatch(reference, /^---\n/);
    assert.equal(reference.trim(), source.split('\n---\n')[1]?.trim());
    const profile = JSON.parse(execFileSync('python3',
      ['-c', 'import json, sys, tomllib; print(json.dumps(tomllib.load(sys.stdin.buffer)))'],
      { input: text(files, base + '.toml'), encoding: 'utf8' }));
    assert.equal(profile.name, role);
    assert.equal(profile.developer_instructions, reference);
    assert.deepEqual(profile.features, { apps: false });
  }
  const bundle = '.agents/plugins/software-engineering';
  for (const name of ['instructions/agent-conduct.md', 'hooks/generated-edit-guard.hooks.json', 'hooks/generated-edit-guard.py'])
    assert.ok(files.has(`${bundle}/${name}`), name);
});

test('github-copilot: a delegated role keeps its frontmatter without the delegation line', t => {
  const files = tree(projectXchg({ source: root, harness: 'github-copilot', out: path.join(temporary(t), 'out') }).out);
  const profile = text(files, '.github/plugin/software-engineering/agents/impact-scout.agent.md');
  assert.match(profile, /^---\nname: impact-scout\n/);
  assert.doesNotMatch(profile, /^delegation\s*:/m);
});
