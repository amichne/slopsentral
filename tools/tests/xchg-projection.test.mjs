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
import { shipped } from './fixtures/skill-policy.mjs';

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
          const bytes = harness === 'codex' ? file.bytes : shipped(path.join(root, 'source', ref.path), name);
          assert.deepEqual(files.get(`${bundle}/skills/${ref.name}/${name}`), { ...file, bytes }, name);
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

// Whether the Codex file of each agent turns app connectors off. The agents with a `delegation` role do.
const APPS_OFF = {
  'delivery-steward': true, 'impact-scout': true, 'openapi-contract-rater': false,
  'proof-reviewer': true, 'schema-type-enforcer': false, 'slice-owner': true,
};

test('codex: xchg writes each agent as the one file that Codex reads', t => {
  const files = tree(projectXchg({ source: root, harness: 'codex', out: path.join(temporary(t), 'out') }).out);
  const catalog = loadCatalog(root);
  /** @type {{ plugins: { name: string, sources: Record<string, string> }[] }} */
  const lock = JSON.parse(text(files, '.agents/plugins/xchg-lock.json'));
  /** @type {string[]} */
  const expected = [];
  /** @type {Record<string, boolean>} */
  const appsOff = {};
  for (const plugin of catalog.plugins) for (const ref of pluginClosure(catalog, plugin).refs.values()) {
    if (ref.type !== 'AGENT') continue;
    const markdown = `agents/${path.basename(ref.path)}`;
    const name = `.agents/plugins/${plugin.name}/${markdown.replace(/\.md$/, '.toml')}`;
    expected.push(name);
    const source = fs.readFileSync(path.join(root, 'source', ref.path), 'utf8');
    const profile = JSON.parse(execFileSync('python3',
      ['-c', 'import json, sys, tomllib; print(json.dumps(tomllib.load(sys.stdin.buffer)))'],
      { input: text(files, name), encoding: 'utf8' }));
    // xchg writes only these keys, because Codex refuses a file with an unknown one.
    const { features, ...prose } = profile;
    assert.deepEqual(Object.keys(prose), ['name', 'description', 'developer_instructions']);
    appsOff[ref.name] = features !== undefined;
    if (appsOff[ref.name]) assert.deepEqual(features, { apps: false });
    assert.equal(text(files, name).endsWith('\n\n[features]\napps = false\n'), appsOff[ref.name], name);
    assert.equal(profile.name, ref.name);
    assert.equal(profile.developer_instructions.trim(), required(source.split(/^---\n/m)[2], name).trim());
    assert.equal(named(lock.plugins, plugin.name).sources[markdown], `source/${ref.path}`);
  }
  assert.deepEqual(appsOff, APPS_OFF);
  // pi-subagents scans .agents recursively. A Markdown profile here would
  // shadow the installed Pi child with an unrestricted project agent.
  const agents = [...files.keys()].filter(name => /^\.agents\/plugins\/[^/]+\/agents\//.test(name));
  assert.deepEqual(agents.sort(), expected.sort());
  const bundle = '.agents/plugins/software-engineering';
  for (const name of ['instructions/agent-conduct.md', 'hooks/generated-edit-guard.hooks.json', 'hooks/generated-edit-guard.py'])
    assert.ok(files.has(`${bundle}/${name}`), name);
});

test('codex: the handoff of parallel-tracks names a file that each role has', t => {
  const files = tree(projectXchg({ source: root, harness: 'codex', out: path.join(temporary(t), 'out') }).out);
  const bundle = '.agents/plugins/software-engineering';
  const handoff = text(files, `${bundle}/skills/parallel-tracks/references/handoff.md`);
  const codex = required(handoff.split('\n').find(line => line.startsWith('- **Codex**')), 'Codex');
  const named = required(/`<plugin>\/(agents\/<role>[^`]*)`/.exec(codex)?.[1], 'the role file');
  for (const role of ['delivery-steward', 'impact-scout', 'proof-reviewer', 'slice-owner'])
    assert.ok(files.has(`${bundle}/${named.replace('<role>', role)}`), named);
});

test('github-copilot: a delegated role states its tools in place of the delegation line', t => {
  const files = tree(projectXchg({ source: root, harness: 'github-copilot', out: path.join(temporary(t), 'out') }).out);
  const profile = text(files, '.github/plugin/software-engineering/agents/impact-scout.agent.md');
  assert.match(profile, /^---\nname: impact-scout\n/);
  assert.match(profile, /^tools: \[read, search\]$/m);
  assert.doesNotMatch(profile, /^delegation\s*:/m);
});
