import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { execFileSync, spawnSync } from 'node:child_process';
import test from 'node:test';
import { loadCatalog, pluginClosure, auditCatalog, auditProfileComposition, catalogReport } from '../catalog.mjs';
import { validateResourceReference } from '../resource-contract.mjs';
import { project } from '../project-marketplaces.mjs';
import { projectXchg, rejectedWith } from './fixtures/projection-source.mjs';
import { named, required } from './fixtures/required.mjs';

/** @typedef {import('../source-types.mts').Catalog} Catalog */

const root = path.resolve(import.meta.dirname, '../..');
const catalog = loadCatalog(root);
// The runtime resource must keep its canonical identity.
const resource = named(catalog.marketplace.resources, 'pkl-agent-runtime');
const fixtureName = 'resource-contract-fixture';
// No authored hook needs a resource, so this fixture hook carries the runtime without its skill.
/** @type {import('../source-types.mts').Reference} */
const hook = { type: 'HOOK', name: 'resource-carrier', path: 'hooks/resource-carrier.hook.json',
  source: { type: 'LOCAL_SOURCE', path: './' } };
const hookDefinition = { ...hook, path: 'hooks/codex/resource-carrier.hooks.json', dependsOn: [resource] };
const hookAdapter = { hooks: { PreToolUse: [{ matcher: 'Edit', hooks: [{ type: 'command',
  command: 'uv run --locked --script hooks/generated-edit-guard.py', timeout: 10 }] }] } };
/** @type {import('../source-types.mts').PluginManifest & { type: string, schemaVersion: number, metadata: { composition: string, owner: string } }} */
const fixturePlugin = {
  type: 'PLUGIN', schemaVersion: 1, name: fixtureName, version: '1.0.0',
  description: 'Isolated runtime resource projection fixture.',
  skills: [], agents: [], instructions: [], hooks: [hook],
  metadata: { composition: 'referential', role: 'advanced', workstream: fixtureName,
    owner: fixtureName, scope: 'Runtime resource contract fixture.',
    dailyDriver: 'Use only inside the isolated projection fixture.', notFor: 'Shipped installation.' },
};
/** @type {Catalog} */
const fixtureCatalog = { ...catalog,
  marketplace: { ...catalog.marketplace, hooks: [...catalog.marketplace.hooks ?? [], hook] },
  definitions: new Map([...catalog.definitions, ['HOOK/resource-carrier', hookDefinition]]),
  plugins: [...catalog.plugins, { ...fixturePlugin, directoryName: fixtureName, files: ['plugin.json'] }] };
/** @param {string} name */
const closure = name => pluginClosure(fixtureCatalog, named(fixtureCatalog.plugins, name));
const pkl = process.env.PKL_BIN;
if (process.argv.includes('--require-native') && !pkl) {
  process.stderr.write(JSON.stringify({ type: 'WORKFLOW_RESOURCE_VERIFICATION_REJECTED', reason: 'PKL_RUNTIME_REQUIRED' }) + '\n');
  process.exit(1);
}
/** @param {import("node:test").TestContext} t */
function temporary(t) {
  const dir = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'workflow resources ')));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

test('resource contract refines immutable data and rejects unsafe or workflow payload references', () => {
  const refined = validateResourceReference(resource);
  assert.equal(refined.type, 'RESOURCE_REFERENCE_VALID');
  assert.ok(Object.isFrozen(refined.reference));
  assert.ok(Object.isFrozen(refined.reference.source));
  for (const patch of [
    { type: 'SKILL' }, { unknown: true }, { source: { type: 'LOCAL_SOURCE', path: '../' } },
    { path: '../outside' }, { path: 'skills/pkl-engineering/SKILL.md' },
    { path: 'skills/pkl-engineering/scripts/../SKILL.md' },
    { path: 'skills/pkl-engineering/scripts/SKILL.md' },
    { path: 'skills/pkl-engineering/scripts/SKILL.MD' },
    { path: 'skills/pkl-engineering/scripts//pkl_agent' },
    { path: 'skills/pkl-engineering/scripts/pkl_agent/' },
    { dependsOn: [{ ...resource, type: 'HOOK' }] },
  ]) assert.equal(validateResourceReference({ ...resource, ...patch }).type, 'RESOURCE_REFERENCE_REJECTED');
});

test('the executable documentation example preserves the canonical runtime dependency', () => {
  const document = fs.readFileSync(path.join(root, 'docs/workflow-resources.md'), 'utf8');
  const [example] = [...document.matchAll(/```json\n([\s\S]*?)\n```/g)].map(([, json = '']) => JSON.parse(json));
  assert.equal(validateResourceReference(example).type, 'RESOURCE_REFERENCE_VALID');
  assert.deepEqual(example, resource);
});

test('Pkl guidance and unselected runtime contracts keep independent composition', () => {
  const workflows = closure('developer-tooling');
  const checks = closure(fixtureName);
  assert.ok([...workflows.refs.keys()].every(k => k.startsWith('SKILL/') || k.startsWith('AGENT/')));
  assert.ok([...checks.refs.keys()].every(k => k.startsWith('HOOK/') || k.startsWith('RESOURCE/')));
  assert.deepEqual([...checks.refs.keys()].filter(k => k.startsWith('RESOURCE/')),
    ['RESOURCE/pkl-agent-runtime', 'RESOURCE/pkl-agent-runtime-lock']);
  for (const name of ['pkl-workflow-default', 'pkl-checked-repository'])
    assert.deepEqual(auditProfileComposition(catalog, named(catalog.profiles, name)), []);
  assert.match(auditProfileComposition(fixtureCatalog, { name: 'duplicate', plugins: [fixtureName, fixtureName] }).join('\n'), /duplicate plugin selection/);
  assert.equal(catalogReport(catalog).schemaVersion, 3);
});

test('resource identity conflicts and cycles stay rejected across shared consumers', () => {
  const modified = { ...fixtureCatalog, plugins: fixtureCatalog.plugins.map(p => p.name !== fixtureName ? p : {
    ...p, resources: [{ ...resource, path: 'skills/pkl-engineering/scripts/other' }],
  }) };
  assert.match(auditCatalog(modified).join('\n'), /canonical marketplace reference|conflicting dependency locations/);
  const cyclic = { ...fixtureCatalog, marketplace: { ...fixtureCatalog.marketplace, resources: [{ ...resource, dependsOn: [resource] }] } };
  assert.match(auditCatalog(cyclic).join('\n'), /dependency cycle at RESOURCE\/pkl-agent-runtime/);
});

for (const [harness, tree] of /** @type {const} */ ([['codex', '.agents/plugins'], ['github-copilot', '.github/plugin']])) {
  test(`${harness}: runtime-only resource is delivered without discovery and executes actual Pkl`, { skip: !pkl }, t => {
    const dir = temporary(t);
    const repo = path.join(dir, 'source-repo');
    fs.mkdirSync(repo);
    fs.cpSync(path.join(root, 'source'), path.join(repo, 'source'), { recursive: true,
      filter: source => !source.split(path.sep).includes('__pycache__') });
    for (const entry of ['tools', 'docs', '.github'])
      fs.cpSync(path.join(root, entry), path.join(repo, entry), { recursive: true,
        filter: source => !source.split(path.sep).includes('node_modules') });
    const pluginDirectory = path.join(repo, 'source/plugins', fixtureName);
    fs.mkdirSync(pluginDirectory);
    fs.writeFileSync(path.join(pluginDirectory, 'plugin.json'), JSON.stringify(fixturePlugin));
    const marketplacePath = path.join(repo, 'source/adaptable.marketplace.json');
    const marketplace = JSON.parse(fs.readFileSync(marketplacePath, 'utf8'));
    marketplace.plugins.push({
      type: 'PLUGIN_ENTRY', name: fixtureName, description: fixturePlugin.description, tags: ['fixture'],
      plugin: { type: 'PLUGIN_REFERENCE', name: fixtureName, version: fixturePlugin.version,
        source: { type: 'LOCAL_SOURCE', path: `./plugins/${fixtureName}` } },
    });
    marketplace.hooks.push(hook);
    fs.writeFileSync(marketplacePath, JSON.stringify(marketplace));
    fs.writeFileSync(path.join(repo, 'source', hook.path), JSON.stringify(hookDefinition));
    fs.writeFileSync(path.join(repo, 'source', hookDefinition.path), JSON.stringify(hookAdapter));
    const casesPath = path.join(repo, 'source/evals/routing/workflow-resource-boundaries.json');
    const routing = JSON.parse(fs.readFileSync(casesPath, 'utf8'));
    const routingCase = { ...required(routing.cases[0], 'routing case'), id: 'resource-carrier-keeps-runtime-contract',
      expectedPrimitive: { type: 'HOOK', name: hook.name } };
    routing.cases.push(routingCase);
    fs.writeFileSync(casesPath, JSON.stringify(routing));
    const benchmark = JSON.parse(fs.readFileSync(path.join(repo, 'source/evals/promptfoo/execution/developer-tooling.json'), 'utf8'));
    benchmark.targetName = fixtureName;
    benchmark.notes = ['Static projection fixture only. No model run.'];
    benchmark.setupQuestions = ['Which isolated directory owns this fixture?'];
    benchmark.verifiers.commands = ['node tools/tests/workflow-resources.test.mjs --require-native'];
    benchmark.scenarios = [{
      type: 'PLUGIN_EVAL_SCENARIO', id: 'runtime-resource-fixture', title: 'Runtime resource fixture',
      purpose: 'Exercise the runtime-only resource contract.',
      routingCaseIds: [routingCase.id],
      expectedPrimitive: routingCase.expectedPrimitive,
      requires: [],
      userInput: 'Run the supplied isolated resource fixture. Do not change remote state.',
      successChecklist: ['The resource executes without a workflow skill and preserves typed failure.'],
    }];
    fs.writeFileSync(path.join(repo, 'source/evals/promptfoo/execution', fixtureName + '.json'), JSON.stringify(benchmark));
    execFileSync('git', ['init', '-q'], { cwd: repo });
    execFileSync('git', ['-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
      '-c', 'commit.gpgsign=false', 'commit', '--allow-empty', '-qm', 'projection fixture'], { cwd: repo });
    const sourceCheck = spawnSync(process.execPath, [path.join(root, 'tools/validate-source-graph.mjs'), '--repo', repo], { encoding: 'utf8' });
    assert.equal(sourceCheck.status, 0, sourceCheck.stdout + sourceCheck.stderr);
    const result = projectXchg({ source: repo, harness, out: path.join(dir, 'projection') });
    const bundle = path.join(result.out, tree, fixtureName);
    const target = path.join(bundle, resource.path);
    assert.deepEqual(fs.readFileSync(target), fs.readFileSync(path.join(root, 'source', resource.path)));
    assert.equal(fs.statSync(target).mode & 0o777, fs.statSync(path.join(root, 'source', resource.path)).mode & 0o777);
    const runtimeLock = `${target}.lock`;
    assert.ok(fs.existsSync(runtimeLock), 'runtime-only projection must supply the adjacent script lock');
    const sourceLock = fs.readFileSync(path.join(root, 'source', `${resource.path}.lock`), 'utf8');
    assert.equal(fs.readFileSync(runtimeLock, 'utf8'), sourceLock);
    assert.ok(fs.readdirSync(bundle, { recursive: true, encoding: 'utf8' }).every(p => path.basename(p) !== 'SKILL.md'));
    const manifest = JSON.parse(fs.readFileSync(path.join(bundle, harness === 'codex' ? '.codex-plugin/plugin.json' : 'plugin.json'), 'utf8'));
    assert.equal(Object.hasOwn(manifest, 'skills'), false);
    const workflowBundle = path.join(result.out, tree, 'developer-tooling');
    const workflowManifest = JSON.parse(fs.readFileSync(path.join(workflowBundle, harness === 'codex' ? '.codex-plugin/plugin.json' : 'plugin.json'), 'utf8'));
    assert.equal(Object.hasOwn(workflowManifest, 'hooks'), false);
    assert.ok(fs.existsSync(path.join(workflowBundle, 'skills/pkl-engineering/SKILL.md')));
    const lock = JSON.parse(fs.readFileSync(path.join(result.out, tree, 'xchg-lock.json'), 'utf8'));
    /** @type {{ name: string, files: Record<string, string> }[]} */
    const plugins = lock.plugins;
    const { files } = named(plugins, fixtureName);
    assert.equal(files[resource.path], 'sha256:' + crypto.createHash('sha256').update(fs.readFileSync(target)).digest('hex'));
    assert.equal(files[`${resource.path}.lock`], 'sha256:' + crypto.createHash('sha256').update(sourceLock).digest('hex'));
    const fixture = path.join(dir, 'fixture');
    fs.mkdirSync(fixture);
    /** @param {string} source */
    function run(source) {
      fs.writeFileSync(path.join(fixture, 'config.pkl'), source);
      return spawnSync('uv', ['run', '--locked', '--script', target, '--workspace', fixture, 'module', 'validate', 'config.pkl'],
        { cwd: fixture, env: { ...process.env, PKL_BIN: pkl }, encoding: 'utf8', timeout: 15000 });
    }
    const accepted = run('value: Int = 42\n');
    assert.equal(accepted.status, 0, accepted.stdout + accepted.stderr);
    const mistyped = run('value: Int = "text"\n');
    assert.notEqual(mistyped.status, 0);
    assert.match(mistyped.stdout + mistyped.stderr, /Expected value of type/);
    const staleLock = sourceLock.replace('>=3.12, <3.14', '>=3.12, <3.13');
    assert.notEqual(staleLock, sourceLock);
    fs.writeFileSync(runtimeLock, staleLock);
    /** The delivered resource must stop before it reads the valid module. */
    const refused = () => {
      const result = run('value: Int = 42\n');
      assert.notEqual(result.status, 0);
      assert.equal(result.stdout, '');
      return result.stderr;
    };
    assert.match(refused(), /lockfile/i);
    assert.equal(fs.readFileSync(runtimeLock, 'utf8'), staleLock);
    fs.unlinkSync(runtimeLock);
    assert.match(refused(), /lockfile/i);
    assert.equal(fs.existsSync(runtimeLock), false);
  });
}

test('resource directories are rejected before an evaluator or output is created', t => {
  const dir = temporary(t);
  const repo = path.join(dir, 'repo');
  fs.mkdirSync(repo);
  fs.cpSync(path.join(root, 'source'), path.join(repo, 'source'), { recursive: true,
    filter: p => !p.split(path.sep).includes('__pycache__') });
  const manifest = path.join(repo, 'source/adaptable.marketplace.json');
  const source = JSON.parse(fs.readFileSync(manifest, 'utf8'));
  source.resources[0].path = 'skills/pkl-engineering/scripts/tests';
  fs.writeFileSync(manifest, JSON.stringify(source));
  const out = path.join(dir, 'output');
  assert.throws(() => project({ source: repo, harness: 'pi', out, pkl: '/not/an/evaluator' }),
    rejectedWith('SOURCE_REJECTED'));
  assert.throws(() => projectXchg({ source: repo, harness: 'codex', out }), rejectedWith('SOURCE_REJECTED'));
  assert.equal(fs.existsSync(out), false);
});
