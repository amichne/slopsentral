import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { execFileSync, spawn, spawnSync } from 'node:child_process';
import test from 'node:test';
import { required } from './fixtures/required.mjs';
import { pathToFileURL } from 'node:url';
import { project } from '../project-marketplaces.mjs';
import { loadCatalog, pluginClosure } from '../catalog.mjs';
import { externalEvidencePaths, fake, native, pkl, projectCopilot, rejectedWith, root, sourceFixture, temporary, tree } from './fixtures/projection-source.mjs';

const compatibilityBaselines = [
  // PROVENANCE.md names the original source. The first fixture commit preserves those exact provider bytes.
  { name: 'original provider compatibility', sourceRevision: '33b2581eb6758bd39f2b51e4b6b517e79d402da7',
    fixtureRevision: 'c1409b05191c20e110e978844e8919bf6a4b9e25' },
  // The uv migration changed the checked-in fixture bytes without updating PROVENANCE.md.
  { name: 'uv provider regression', sourceRevision: '774716ce2cdee28133d463ae865f4c67bef68fb4',
    fixtureRevision: '774716ce2cdee28133d463ae865f4c67bef68fb4' },
];
/** @typedef {ReturnType<typeof tree>} Files */
/**
 * @param {Files} files
 * @param {string} name
 */
const text = (files, name) => required(files.get(name), name).bytes.toString('utf8');
/**
 * @param {Files} files
 * @param {string} prefix
 */
function checksum(files, prefix) {
  const hash = crypto.createHash('sha256');
  const single = files.get(prefix);
  if (single) hash.update(single.bytes);
  else for (const [key, file] of [...files].filter(([key]) => key.startsWith(prefix + '/')).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0))
    hash.update(key.slice(prefix.length + 1)).update('\0').update(file.bytes).update('\0');
  return 'sha256:' + hash.digest('hex');
}

for (const [harness, prefix, published] of /** @type {const} */ ([
  ['codex', '.agents/plugins', project], ['github-copilot', '.github/plugin', projectCopilot], ['amp', '.amp/plugins', project]])) {
  test(`${harness}: complete deterministic current projection, source bytes, modes, and digests`, native, t => {
    const dir = temporary(t);
    const first = published({ source: root, harness, out: path.join(dir, 'first'), pkl });
    const second = published({ source: root, harness, out: path.join(dir, 'second'), pkl });
    assert.equal(first.type, 'PROJECTED');
    assert.deepEqual(tree(first.out), tree(second.out), 'repeated projections must be byte and mode identical');
    const files = tree(first.out);
    const catalog = loadCatalog(root);
    /** @type {{ plugins: { name: string }[] }} */
    const market = JSON.parse(text(files, prefix + '/marketplace.json'));
    assert.deepEqual(market.plugins.map(p => p.name), catalog.marketplace.plugins.map(p => p.name));
    for (const plugin of catalog.plugins) for (const ref of pluginClosure(catalog, plugin).refs.values()) {
      if (ref.type !== 'SKILL') continue;
      const original = tree(path.join(root, 'source', ref.path));
      for (const [name, file] of original) {
        if (name.endsWith('.pyc') || name.split('/').some(p => ['__pycache__', '.ruff_cache', '.pytest_cache', 'build', 'dist', 'target'].includes(p))) continue;
        assert.deepEqual(files.get(prefix + '/' + plugin.name + '/skills/' + ref.name + '/' + name), file);
      }
    }
    if (harness === 'codex') {
      /** @param {string} name */
      const plugin = name => JSON.parse(text(files, prefix + '/' + name + '/.codex-plugin/plugin.json'));
      for (const role of ['impact-scout', 'proof-reviewer', 'slice-owner']) {
        const base = prefix + '/software-engineering/agents/' + role + '.agent';
        const source = fs.readFileSync(path.join(root, 'source/agents', role + '.agent.md'), 'utf8');
        // pi-subagents scans .agents recursively. A second profile here would
        // shadow the installed Pi child with an unrestricted project agent.
        const reference = text(files, base + '.md');
        assert.doesNotMatch(reference, /^---\n/);
        assert.equal(reference.trim(), source.split('\n---\n')[1]?.trim());
        const toml = text(files, base + '.toml');
        const profile = JSON.parse(execFileSync('python3',
          ['-c', 'import json, sys, tomllib; print(json.dumps(tomllib.load(sys.stdin.buffer)))'], { input: toml, encoding: 'utf8' }));
        assert.equal(profile.name, role);
        assert.equal(profile.developer_instructions, reference);
        assert.deepEqual(profile.features, { apps: false });
      }
      // Codex activates only automatic hooks; the opt-in guard ships as a reference file.
      assert.deepEqual(plugin('software-engineering').hooks, ['./hooks/agent-conduct-context.hooks.json']);
      assert.equal(plugin('repository-knowledge').hooks, undefined);
      assert.ok(files.has(prefix + '/software-engineering/instructions/agent-conduct.md'));
      for (const [owner, name] of /** @type {const} */ ([
        ['software-engineering', 'generated-edit-guard'],
      ])) {
        assert.ok(files.has(prefix + '/' + owner + '/hooks/' + name + '.hooks.json'), name);
        assert.ok(files.has(prefix + '/' + owner + '/hooks/' + name + '.py'), name);
        assert.equal(files.has(prefix + '/' + owner + '/hooks/hooks.json'), false, owner);
      }
    }
    if (harness === 'github-copilot') {
      const profile = text(files, prefix + '/software-engineering/agents/impact-scout.agent.md');
      assert.doesNotMatch(profile, /^delegation:/m);
      /** @type {{ plugins: { path: string, files: Record<string, string> }[] }} */
      const lock = JSON.parse(text(files, prefix + '/xchg-lock.json'));
      for (const plugin of lock.plugins) for (const [name, digest] of Object.entries(plugin.files))
        assert.equal(digest, checksum(files, plugin.path + '/' + name));
    }
    if (harness === 'codex' || harness === 'amp') {
      const lock = JSON.parse(text(files, prefix + '/marketplace-lock.json'));
      for (const plugin of lock.plugins) for (const ref of plugin.references)
        assert.equal(ref.sha256, checksum(files, prefix + '/' + plugin.name + '/' + ref.targetPath));
    }
  });
}

/**
 * The current Pkl projector with the schemas and validator of `repo`. The Pkl projector still
 * publishes Codex, so its current mapping must reproduce the historical bytes.
 * @param {string} runtime
 * @param {string} repo
 */
function currentProjector(runtime, repo) {
  fs.mkdirSync(path.join(runtime, 'source'), { recursive: true });
  fs.cpSync(path.join(repo, 'tools'), path.join(runtime, 'tools'), { recursive: true });
  fs.cpSync(path.join(repo, 'source/schemas'), path.join(runtime, 'source/schemas'), { recursive: true });
  fs.symlinkSync(path.join(root, 'node_modules'), path.join(runtime, 'node_modules'), 'dir');
  // Copy the current projector unchanged so this proves current mapping compatibility, not an old projector replay.
  for (const name of ['project-marketplaces.mjs', 'project_marketplaces.py', 'catalog.mjs', 'frontmatter.mjs', 'resource-contract.mjs', 'routing-source-evidence.mjs'])
    fs.copyFileSync(path.join(root, 'tools', name), path.join(runtime, 'tools', name));
  fs.cpSync(path.join(root, 'tools/projection'), path.join(runtime, 'tools/projection'), { recursive: true });
  fs.mkdirSync(path.join(runtime, 'source/schemas/primitives'), { recursive: true });
  fs.copyFileSync(path.join(root, 'source/schemas/primitives/resource-reference.schema.json'),
    path.join(runtime, 'source/schemas/primitives/resource-reference.schema.json'));
}

/**
 * The projector that wrote the fixtures at `revision`. xchg publishes GitHub Copilot now and rejects
 * these sources, so the old publication is replayed with its own projector.
 * @param {string} runtime
 * @param {string} _repo
 * @param {string} revision
 */
function historicalProjector(runtime, _repo, revision) {
  fs.mkdirSync(runtime);
  const archive = execFileSync('git', ['archive', '--format=tar', revision, '--', 'tools', 'source/schemas'],
    { cwd: root, maxBuffer: 32 * 1024 * 1024 });
  execFileSync('tar', ['-xf', '-', '-C', runtime], { input: archive });
  fs.symlinkSync(path.join(root, 'node_modules'), path.join(runtime, 'node_modules'), 'dir');
}

for (const [harness, install] of /** @type {const} */ ([['codex', currentProjector], ['github-copilot', historicalProjector]]))
for (const baseline of compatibilityBaselines) test(`${harness}: ${baseline.name} from pinned source and fixtures`, native, t => {
  const dir = temporary(t);
  const repo = path.join(dir, 'historical-source');
  fs.mkdirSync(repo);
  const archive = execFileSync('git', ['archive', '--format=tar', baseline.sourceRevision, '--', 'source', 'tools'],
    { cwd: root, maxBuffer: 32 * 1024 * 1024 });
  execFileSync('tar', ['-xf', '-', '-C', repo], { input: archive });
  const external = externalEvidencePaths(repo).filter(ref => !fs.existsSync(path.join(repo, ref)));
  if (external.length) {
    const evidence = execFileSync('git', ['archive', '--format=tar', baseline.sourceRevision, '--', ...external],
      { cwd: root, maxBuffer: 32 * 1024 * 1024 });
    execFileSync('tar', ['-xf', '-', '-C', repo], { input: evidence });
  }
  execFileSync('git', ['init', '-q'], { cwd: repo });
  execFileSync('git', ['fetch', '--quiet', '--no-tags', '--depth=1', root, baseline.sourceRevision], { cwd: repo });
  execFileSync('git', ['update-ref', 'HEAD', baseline.sourceRevision], { cwd: repo });
  assert.equal(execFileSync('git', ['rev-parse', 'HEAD'], { cwd: repo, encoding: 'utf8' }).trim(), baseline.sourceRevision);
  // Historical source uses its original policy gate. Current uv policy intentionally rejects its old hook commands.
  // Keep runtime schemas separate so the archived source remains unchanged.
  const runtime = path.join(dir, 'projector');
  install(runtime, repo, baseline.fixtureRevision);
  const sourceCheck = spawnSync(process.execPath, [path.join(runtime, 'tools/validate-source-graph.mjs'), '--repo', repo], { encoding: 'utf8' });
  assert.equal(sourceCheck.status, 0, sourceCheck.stdout + sourceCheck.stderr);
  const output = execFileSync(process.execPath, [path.join(runtime, 'tools/project-marketplaces.mjs'),
    '--source', repo, '--harness', harness, '--out', path.join(dir, 'historical-projection'), '--pkl-bin', required(pkl, 'PKL_BIN')],
    { encoding: 'utf8', maxBuffer: 4 * 1024 * 1024 });
  const result = JSON.parse(output);
  assert.equal(result.type, 'PROJECTED');
  const files = tree(result.out);
  const fixtureRepo = path.join(dir, 'pinned-fixtures');
  fs.mkdirSync(fixtureRepo);
  const fixturePath = 'tools/tests/fixtures/projection-v1/' + harness;
  // Git archives with tar.umask 0002 by default, and tar run as root keeps those modes.
  // Pin the archive umask so the expected modes match a checkout for every user.
  const fixtureArchive = execFileSync('git', ['-c', 'tar.umask=0022', 'archive', '--format=tar', baseline.fixtureRevision, '--', fixturePath],
    { cwd: root, maxBuffer: 4 * 1024 * 1024 });
  execFileSync('tar', ['-xf', '-', '-C', fixtureRepo], { input: fixtureArchive });
  const expected = tree(path.join(fixtureRepo, fixturePath));
  if (baseline.name === 'uv provider regression') {
    assert.deepEqual(tree(path.join(root, fixturePath)), expected, 'checked-in uv fixtures must preserve their pinned bytes and modes');
  }
  assert.ok(expected.size > 0, 'historical compatibility must compare actual fixtures');
  for (const [key, value] of expected) {
    assert.ok(files.has(key), `historical projection must include ${key}`);
    assert.deepEqual(files.get(key)?.bytes, value.bytes, `pinned provider compatibility: ${key}`);
  }
});

test('unsupported harness and existing or repository output fail before writing', t => {
  const dir = temporary(t);
  const existing = path.join(dir, 'existing');
  fs.mkdirSync(existing);
  fs.writeFileSync(path.join(existing, 'sentinel'), 'preserved');
  for (const [harness, out, code] of /** @type {[string, string, string][]} */ ([
    ['unknown', path.join(dir, 'unused'), 'INVALID_INVOCATION'],
    ['codex', existing, 'OUTPUT_EXISTS'],
    ['codex', path.join(root, 'source', 'projection'), 'UNSAFE_PATH'],
  ])) assert.throws(() => project({ source: root, harness, out }), rejectedWith(code));
  const dangling = path.join(dir, 'dangling');
  fs.symlinkSync(path.join(dir, 'absent'), dangling);
  assert.throws(() => project({ source: root, harness: 'codex', out: dangling }), rejectedWith('OUTPUT_EXISTS'));
  assert.equal(fs.readFileSync(path.join(existing, 'sentinel'), 'utf8'), 'preserved');
});

test('malformed evaluation and incomplete plans cannot create output; diagnostics exclude source text', t => {
  for (const behavior of [
    "process.stderr.write('PRIVATE SOURCE PAYLOAD'); process.exit(3);",
    "process.stdout.write(JSON.stringify({type:'PROJECTION_PLAN',schemaVersion:1,harness:'codex',plugins:[],files:[]}));",
  ]) {
    const { dir, executable } = fake(t, behavior);
    const out = path.join(dir, 'output');
    assert.throws(() => project({ source: root, harness: 'codex', out, pkl: executable }), /** @param {Error & { outcome?: { code: string } }} error */ error =>
      rejectedWith('PKL_REJECTED', 'INVALID_PLAN')(error) && !JSON.stringify(error.outcome).includes('PRIVATE SOURCE'));
    assert.equal(fs.existsSync(out), false);
    assert.deepEqual(fs.readdirSync(dir), ['fake-pkl']);
  }
});

test('a noisy evaluator is stopped at the diagnostic size limit before publication', t => {
  const { dir, executable } = fake(t, `
    const fs = require('node:fs');
    process.stderr.end(Buffer.alloc(40 * 1024 * 1024),
      () => fs.writeFileSync(process.argv[1] + '.exceeded', 'emitted 40 MiB'));
  `);
  const out = path.join(dir, 'output');
  assert.throws(() => project({ source: root, harness: 'codex', out, pkl: executable }),
    rejectedWith('PKL_REJECTED'));
  assert.equal(fs.existsSync(out), false);
  assert.equal(fs.existsSync(executable + '.exceeded'), false);
});

test('agent headers reject ambiguous delegation before a host can inherit tools', t => {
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
    const check = spawnSync(process.execPath, [path.join(root, 'tools/validate-source-graph.mjs'), '--repo', repo], { encoding: 'utf8' });
    assert.equal(check.status, 1, key);
    assert.match(check.stdout + check.stderr, reason);
  }
});

test('CLI emits a finite rejected outcome for invalid invocation', () => {
  const result = spawnSync(process.execPath, ['tools/project-marketplaces.mjs', '--harness', 'unknown', '--source', root, '--out', '/tmp/unused-projection'], { cwd: root, encoding: 'utf8' });
  assert.equal(result.status, 1);
  assert.equal(JSON.parse(result.stderr).code, 'INVALID_INVOCATION');
  assert.equal(result.stdout, '');
});

test('atomic publication preserves existing empty directories and admits one competing writer', async t => {
  const dir = temporary(t);
  const helper = path.join(root, 'tools/projection/publish_directory.py');
  /** @param {string} name */
  const stage = name => {
    const directory = path.join(dir, name);
    fs.mkdirSync(directory);
    fs.writeFileSync(path.join(directory, 'winner'), name);
    return directory;
  };
  const existing = path.join(dir, 'existing');
  fs.mkdirSync(existing);
  assert.deepEqual(JSON.parse(execFileSync('python3', [helper, stage('three'), existing], { encoding: 'utf8' })),
    { type: 'PUBLISH_REJECTED', reason: 'OUTPUT_EXISTS' });
  assert.deepEqual(fs.readdirSync(existing), []);
  const target = path.join(dir, 'target');
  /** @type {(directory: string) => Promise<{ type: string, reason?: string }>} */
  const publish = directory => new Promise((resolve, reject) => {
    const child = spawn('python3', [helper, directory, target]);
    let output = '';
    child.stdout.on('data', bytes => { output += bytes; });
    child.on('error', reject);
    child.on('close', code => code === 0 ? resolve(JSON.parse(output)) : reject(new Error('publication boundary failed')));
  });
  const outcomes = await Promise.all([stage('one'), stage('two')].map(publish));
  assert.deepEqual(outcomes.map(o => o.type).sort(), ['PUBLISHED', 'PUBLISH_REJECTED']);
  assert.equal(outcomes.find(o => o.type === 'PUBLISH_REJECTED')?.reason, 'OUTPUT_EXISTS');
  const winner = fs.readFileSync(path.join(target, 'winner'), 'utf8');
  assert.ok(['one', 'two'].includes(winner));
  assert.equal(fs.existsSync(path.join(dir, winner)), false);
  assert.equal(fs.readFileSync(path.join(dir, winner === 'one' ? 'two' : 'one', 'winner'), 'utf8'), winner === 'one' ? 'two' : 'one');
});

// Exercise the native typed boundary, independently of the source graph gate.
test('Pkl rejects impossible asset variants and unknown nested input fields', native, t => {
  const dir = temporary(t);
  for (const name of ['Schema.pkl', 'Decode.pkl', 'Targets.pkl', 'Project.pkl', 'Amp.pkl', 'Pi.pkl'])
    fs.copyFileSync(path.join(root, 'tools/projection', name), path.join(dir, name));
  const base = { type: 'SKILL', name: 'fixture', sourcePath: 'source/skills/fixture', sha256: 'sha256:' + 'a'.repeat(64) };
  const references = [
    { ...base, hook: {} },
    { ...base, type: 'AGENT' },
    { ...base, type: 'AGENT', text: '---\nname: fixture\ndescription: Test\ndelegation: editor\n---\nBody' },
    { ...base, type: 'UNKNOWN' },
    { ...base, sourcePath: '../outside' },
    { ...base, type: 'RESOURCE', sourcePath: 'source/skills/fixture/SKILL.md' },
    { ...base, type: 'RESOURCE', sourcePath: 'source/skills/fixture/scripts/SKILL.MD' },
    { ...base, type: 'RESOURCE', sourcePath: 'source/skills/fixture/scripts/../runtime' },
    { ...base, type: 'RESOURCE', sourcePath: 'outside/skills/fixture/scripts/runtime' },
    { ...base, type: 'RESOURCE', sourcePath: 'source/skills/fixture/scripts/runtime/' },
    { ...base, type: 'HOOK', hook: { type: 'HOOK', name: 'fixture', source: { type: 'LOCAL_SOURCE', path: './' },
      path: 'hooks/fixture.json', adapter: { hooks: { Stop: [{ hooks: [{ type: 'command', command: 'true', unknown: 'field' }] }] } } } },
    { ...base, type: 'HOOK', hook: { type: 'HOOK', name: 'fixture', source: { type: 'LOCAL_SOURCE', path: './' },
      path: 'hooks/fixture.json', adapter: { hooks: { Stop: [{ hooks: [{ type: 'command', command: 'true', commandWindows: 'true' }] }] } } } },
    { ...base, type: 'HOOK', hook: { type: 'HOOK', name: 'fixture', source: { type: 'LOCAL_SOURCE', path: './' },
      path: 'hooks/fixture.json', adapter: { hooks: { Stop: [{ hooks: [{ type: 'command', command: 'true' }] }] } },
      dependsOn: [{ type: 'RESOURCE', name: 'runtime', source: { type: 'LOCAL_SOURCE', path: './' },
        path: 'skills/fixture/scripts/runtime', dependsOn: [{ type: 'SKILL', name: 'fixture',
          source: { type: 'LOCAL_SOURCE', path: './' }, path: 'skills/fixture' }] }] } },
  ];
  for (const ref of references) {
    const input = { name: 'fixture', owner: { name: 'Fixture' }, description: 'Fixture', generatedAt: '2026-10-10T00:00:00Z',
      sourceSha: 'a'.repeat(40), phase: 'PLAN', projectedDigests: {}, plugins: [{ name: 'fixture', version: '1.0.0',
        description: 'Fixture', interface: {}, tags: [], references: [ref] }] };
    const file = path.join(dir, 'input.json');
    fs.writeFileSync(file, JSON.stringify(input));
    const result = spawnSync(required(pkl, 'PKL_BIN'), ['eval', '--no-project', '--no-cache', '--root-dir', dir, '--allowed-modules', '^pkl:,^file:',
      '--allowed-resources', '^prop:,^file:', '-p', 'harness=codex', '-p', 'input=' + pathToFileURL(file).href, path.join(dir, 'Project.pkl')],
      { encoding: 'utf8', timeout: 10000 });
    assert.notEqual(result.status, 0, 'invalid asset state must fail native Pkl evaluation');
    assert.equal(result.stdout, '');
  }
});
