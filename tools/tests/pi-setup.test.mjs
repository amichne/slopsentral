import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { required } from './fixtures/required.mjs';
import { pathToFileURL } from 'node:url';
import { install, qualify, rollback, shellQuote } from '../setup-pi.mts';
import { DefaultResourceLoader, SettingsManager } from '@earendil-works/pi-coding-agent';

import { composedPromptNames, composedSkillNames } from './fixtures/composed-skills.mjs';

const uv = process.env.UV_BIN ?? 'uv';
const root = path.resolve(import.meta.dirname, '../..');
test('bootstrap --help is offline and describes native setup and recovery', () => {
  const environment = { ...process.env };
  delete environment.SLOPSENTRAL_PI_VERSION;
  const result = spawnSync('/bin/sh', [path.join(root, 'tools/install-pi.sh'), '--help'], { env: environment, encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /native Pi/);
  assert.match(result.stdout, /--rollback/);
  assert.match(result.stdout, /--project/);
});

/** @param {string | Buffer} value */
const hash = value => crypto.createHash('sha256').update(value).digest('hex');
/** @param {unknown} value */
const json = value => Buffer.from(JSON.stringify(value));
/** @param {import("node:test").TestContext} t */
function workspace(t) {
  const directory = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "Pi setup 'literal; $fixture ")));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const cwd = path.join(directory, 'project'), agentDir = path.join(directory, 'agent');
  fs.mkdirSync(cwd); fs.mkdirSync(agentDir);
  const oldHome = process.env.HOME; process.env.HOME = directory;
  t.after(() => { if (oldHome === undefined) delete process.env.HOME; else process.env.HOME = oldHome; });
  return { directory, cwd, agentDir, project: false };
}
test('native helper starts through a symlinked temporary directory', t => {
  const { directory } = workspace(t);
  const real = path.join(directory, 'real'), alias = path.join(directory, 'temporary alias');
  fs.mkdirSync(real); fs.symlinkSync(real, alias, 'dir');
  fs.copyFileSync(path.join(root, 'tools/setup-pi.mts'), path.join(real, 'setup-pi.mts'));
  for (const [folder, flags] of /** @type {[string, string[]][]} */ ([[real, []], [alias, []], [alias, ['--preserve-symlinks-main']]])) {
    const result = spawnSync(process.execPath, [...flags, path.join(folder, 'setup-pi.mts'), '--help'], { encoding: 'utf8' });
    assert.equal(result.status, 0, result.stderr);
    assert.match(result.stdout, /Slopsentral native Pi setup/, folder);
  }
});

test('library imports from stdin and eval do not invoke setup', () => {
  const input = 'await import(' + JSON.stringify(pathToFileURL(path.join(root, 'tools/setup-pi.mts')).href) + '); console.log("library import completed");';
  for (const [args, options] of /** @type {[string[], { input?: string }][]} */ ([[['--input-type=module', '-'], { input }], [['--input-type=module', '--eval', input], {}]])) {
    const result = spawnSync(process.execPath, args, { ...options, encoding: 'utf8' });
    assert.equal(result.status, 0, result.stderr);
    assert.equal(result.stdout, 'library import completed\n');
  }
});

/**
 * @param {string} file
 * @param {unknown} value
 */
function write(file, value) { fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, json(value)); }
/**
 * Write a native package and pack it with the release packager. That packager refuses shared
 * instruction text, so an instruction selects the skills-only archive that setup also admits.
 * @param {string} directory
 */
function bundle(directory, version = '0.1.123', instruction = '') {
  const parent = path.join(directory, 'input-' + version + '-' + crypto.randomUUID()), pkg = path.join(parent, 'package');
  fs.mkdirSync(path.join(pkg, 'owner/skills/example'), { recursive: true });
  fs.writeFileSync(path.join(pkg, 'owner/skills/example/SKILL.md'), '---\nname: example\ndescription: A native fixture skill.\n---\nUse the fixture.\n');
  const skills = ['./owner/skills/example'];
  const pi = instruction ? { skills } : { skills, prompts: [], extensions: [] };
  write(path.join(pkg, 'package.json'), { name: 'slopsentral-pi', version, type: 'module', pi });
  if (instruction) {
    write(path.join(pkg, 'marketplace.json'), {});
    fs.writeFileSync(path.join(pkg, 'AGENTS.md'), instruction);
    const packed = spawnSync('tar', ['-czf', '-', 'package'], { cwd: parent });
    assert.equal(packed.status, 0);
    return packed.stdout;
  }
  writeXchgRoot(pkg);
  const out = path.join(directory, 'packed-' + crypto.randomUUID());
  const packed = spawnSync(uv, ['run', '--locked', '--script', 'tools/package_pi.py', pkg, out, '--version', version], { cwd: root, encoding: 'utf8' });
  assert.equal(packed.status, 0, packed.stderr + packed.stdout);
  return fs.readFileSync(JSON.parse(packed.stdout).archive);
}
/**
 * The catalog and the lock that xchg writes beside the one plugin of the fixture.
 * @param {string} pkg
 */
function writeXchgRoot(pkg) {
  write(path.join(pkg, 'marketplace.json'), { name: 'slopsentral', plugins: [{ name: 'owner', path: 'owner' }] });
  const plugin = path.join(pkg, 'owner');
  const names = fs.readdirSync(plugin, { recursive: true, encoding: 'utf8' }).filter(name => fs.statSync(path.join(plugin, name)).isFile()).sort();
  write(path.join(pkg, 'xchg-lock.json'), { type: 'XCHG_LOCK', schemaVersion: 1, host: 'pi', marketplace: 'slopsentral',
    plugins: [{ name: 'owner', path: '.pi/slopsentral/owner',
      executables: names.filter(name => fs.statSync(path.join(plugin, name)).mode & 0o111),
      files: Object.fromEntries(names.map(name => [name, 'sha256:' + hash(fs.readFileSync(path.join(plugin, name)))])) }] });
}
/**
 * Write the tree that xchg projects for one plugin, which has one executable script.
 * @param {string} directory
 * @param {Record<string, unknown>} [fields] more fields of the root `package.json`
 */
function projected(directory, fields = {}) {
  const pkg = path.join(directory, 'package'), skill = path.join(pkg, 'owner/skills/example');
  fs.mkdirSync(skill, { recursive: true });
  fs.writeFileSync(path.join(skill, 'SKILL.md'), '---\nname: example\ndescription: A native fixture skill.\n---\nUse the fixture.\n');
  fs.writeFileSync(path.join(skill, 'run.sh'), '#!/bin/sh\n', { mode: 0o755 });
  write(path.join(pkg, 'package.json'), { name: 'slopsentral-pi', version: '0.1.123', pi: { skills: ['./owner/skills/example'], prompts: [], extensions: [] }, ...fields });
  writeXchgRoot(pkg);
  return pkg;
}
/**
 * Archive a tree without the release packager, so that only setup can reject it.
 * @param {string} pkg
 */
async function admit(pkg) {
  const packed = spawnSync('tar', ['-czf', '-', 'package'], { cwd: path.dirname(pkg) });
  assert.equal(packed.status, 0);
  return qualify(producer(packed.stdout).client);
}
/** @param {Buffer} archive */
function producer(archive, version = '0.1.123', schema = 1) {
  const revision = 'a'.repeat(40), tree = 'c'.repeat(40), tag = 'slopsentral-v' + version;
  const candidate = { schema_version: schema, repository: 'amichne/slopsentral', source_revision: revision, source_tree: tree, run_id: 101, run_number: schema === 1 ? Number(version.split('.').at(-1)) : 123, run_attempt: 1, event: 'push', version, archive: 'slopsentral-pi-' + version + '.tgz', sha256: hash(archive), size: archive.length };
  const promotion = { schema_version: schema, repository: candidate.repository, source_revision: revision, merged_revision: revision, source_tree: tree, version, main_run_id: 101, main_run_attempt: 1, build_run_id: 101, build_run_attempt: 1, candidate_sha256: hash(json(candidate)), archive_sha256: hash(archive) };
  const setup = { schema_version: schema, repository: candidate.repository, source_revision: revision, version, candidate_sha256: hash(json(candidate)), files: ['install-pi.sh', 'setup-pi.mts'].map(file => ({ file, sha256: hash(fs.readFileSync(path.join(root, 'tools', file))), size: fs.statSync(path.join(root, 'tools', file)).size })) };
  const bytes = new Map([['candidate.json', json(candidate)], ['promotion.json', json(promotion)], ['setup.json', json(setup)], [candidate.archive, archive]]);
  const release = { tag_name: tag, draft: false, prerelease: false, assets: [...bytes].map(([name, value]) => ({ name, size: value.length, digest: 'sha256:' + hash(value), browser_download_url: 'https://github.com/amichne/slopsentral/releases/download/' + tag + '/' + name })) };
  const run = { id: 101, repository: { full_name: candidate.repository }, path: '.github/workflows/validate-source.yml', head_sha: revision, head_branch: 'main', event: 'push', status: 'completed', conclusion: 'success', run_attempt: 1, run_number: candidate.run_number };
  /** @type {[string, string[]][]} */
  const steps = [
    ['Validate marketplace source', ['Compile Kotlin concepts and forbidden calls', 'Validate Pkl facade against native Pkl', 'Project all three harnesses and execute installed adapter contracts']],
    ['Retain tested Pi candidate', ['Examine every Pi contract through the native host', 'Install the candidate archive through the native Pi CLI', 'Test native setup and recovery', 'Retain the tested setup installer']],
  ];
  const jobs = { jobs: steps.map(([name, names]) => ({ name, conclusion: 'success', steps: names.map(name => ({ name, conclusion: 'success' })) })) };
  const source = { encoding: 'base64', content: json({ name: 'slopsentral', version }).toString('base64') };
  /** @type {Map<string, unknown>} */
  const routes = new Map();
  for (const [route, answer] of /** @type {[string, unknown][]} */ ([['/contents/package.json?ref=' + revision, source], ['/releases/latest', release], ['/releases/tags/' + tag, release], ['/actions/runs/101', { ...run, run_attempt: 2, conclusion: 'failure' }], ['/actions/runs/101/attempts/1', run], ['/actions/runs/101/attempts/1/jobs?per_page=100', jobs], ['/git/commits/' + revision, { tree: { sha: tree } }], ['/git/ref/tags/' + tag, { object: { type: 'commit', sha: revision } }]])) routes.set(route, answer);
  /** @type {import('../setup-pi.mts').Client} */
  const client = { json: async route => { assert.ok(routes.has(route), route); return structuredClone(routes.get(route)); }, bytes: async url => required(bytes.get(url.split('/').at(-1) ?? ''), url) };
  return { source, run, jobs, bytes, release, client };
}

test('shared release versions qualify independently of run numbers and remain recoverable', async t => {
  const options = workspace(t);
  const fixture = producer(bundle(options.directory, '4.0.1'), '4.0.1', 2);
  assert.equal(fixture.run.run_number, 123);
  const admitted = await qualify(fixture.client, '4.0.1');
  assert.equal(admitted.version, '4.0.1');
  assert.equal((await install(admitted, options)).status, 'INSTALLED');
  rollback(options);
  assert.equal(fs.existsSync(path.join(options.agentDir, 'settings.json')), false);
  fixture.source.content = json({ version: '4.0.2' }).toString('base64');
  await assert.rejects(qualify(fixture.client, '4.0.1'), /Source release version differs/);
});

test('clean and repeat setup preserve unrelated configuration and native discovery', async t => {
  const options = workspace(t);
  const unrelated = { model: 'user-model', custom: { keep: true }, packages: [] };
  write(path.join(options.agentDir, 'settings.json'), unrelated);
  fs.writeFileSync(path.join(options.agentDir, 'auth.json'), 'authentication sentinel');
  const fixture = producer(bundle(options.directory));
  const admitted = await qualify(fixture.client);
  const first = await install(admitted, options);
  assert.equal(first.status, 'INSTALLED');
  const settings = JSON.parse(fs.readFileSync(path.join(options.agentDir, 'settings.json'), 'utf8'));
  assert.equal(settings.model, unrelated.model); assert.deepEqual(settings.custom, unrelated.custom); assert.equal(settings.packages.length, 1);
  const transaction = fs.readFileSync(path.join(first.state, 'transaction.json'));
  assert.equal((await install(await qualify(fixture.client), options)).status, 'CURRENT');
  assert.deepEqual(fs.readFileSync(path.join(first.state, 'transaction.json')), transaction);
  const manager = SettingsManager.create(options.cwd, options.agentDir);
  const loader = new DefaultResourceLoader({ cwd: options.cwd, agentDir: options.agentDir, settingsManager: manager });
  await loader.reload();
  assert.deepEqual(loader.getSkills().skills.map(skill => skill.name), ['example']);
  assert.deepEqual(loader.getExtensions().errors, []);
  assert.equal(loader.getExtensions().extensions.some(extension => extension.path.includes('slopsentral-setup')), false);
  assert.equal(fs.readFileSync(path.join(options.agentDir, 'auth.json'), 'utf8'), 'authentication sentinel');
  rollback(options);
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(options.agentDir, 'settings.json'), 'utf8')), unrelated);
});

test('upgrade removes legacy filtered, project-shadowing and local-path registrations, preserving old records', async t => {
  const options = workspace(t), old = path.join(options.directory, 'legacy package');
  write(path.join(old, 'package.json'), { name: 'slopsentral-pi', pi: { extensions: ['./extensions/slopsentral.ts'], skills: [] } });
  fs.mkdirSync(path.join(old, 'extensions')); fs.writeFileSync(path.join(old, 'extensions/slopsentral.ts'), 'throw Error("old runtime loaded");');
  const source = 'npm:slopsentral-pi@https://github.com/amichne/slopsentral/releases/download/slopsentral-v0.1.243/slopsentral-pi-0.1.243.tgz';
  const personal = { packages: [{ source, skills: [], extensions: ['./extensions/slopsentral.ts'] }, old], extensions: [path.join(old, 'extensions/slopsentral.ts')], custom: { preserved: true } };
  const project = { packages: [source], model: 'project-model' };
  write(path.join(options.agentDir, 'settings.json'), personal); write(path.join(options.cwd, '.pi/settings.json'), project);
  const journal = path.join(options.agentDir, 'sessions/old-session.jsonl'); fs.mkdirSync(path.dirname(journal)); fs.writeFileSync(journal, 'old slopsentral-profile and journal sentinel');
  await install(await qualify(producer(bundle(options.directory)).client), options);
  const current = JSON.parse(fs.readFileSync(path.join(options.agentDir, 'settings.json'), 'utf8'));
  assert.equal(current.packages.length, 1); assert.equal(typeof current.packages[0], 'string'); assert.deepEqual(current.extensions, []); assert.deepEqual(current.custom, personal.custom);
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(options.cwd, '.pi/settings.json'), 'utf8')), { packages: [], model: 'project-model' });
  const loader = new DefaultResourceLoader({ cwd: options.cwd, agentDir: options.agentDir, settingsManager: SettingsManager.create(options.cwd, options.agentDir) }); await loader.reload();
  assert.deepEqual(loader.getSkills().skills.map(skill => skill.name), ['example']); assert.deepEqual(loader.getExtensions().errors, []);
  assert.equal(loader.getExtensions().extensions.some(e => e.path.startsWith(old)), false);
  assert.equal(fs.readFileSync(journal, 'utf8'), 'old slopsentral-profile and journal sentinel');
  rollback(options);
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(options.agentDir, 'settings.json'), 'utf8')), personal);
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(options.cwd, '.pi/settings.json'), 'utf8')), project);
});

test('project instructions preserve existing text, occur once, and respect native project trust', async t => {
  const options = { ...workspace(t), project: true }, instruction = 'Scoped fixture instruction.\n';
  fs.writeFileSync(path.join(options.cwd, 'AGENTS.md'), '# Existing project\nPreserve me.\n');
  const original = fs.readFileSync(path.join(options.cwd, 'AGENTS.md'));
  await install(await qualify(producer(bundle(options.directory, '0.1.123', instruction)).client), options);
  await install(await qualify(producer(bundle(options.directory, '0.1.123', instruction)).client), options);
  const updated = fs.readFileSync(path.join(options.cwd, 'AGENTS.md'), 'utf8');
  assert.ok(updated.startsWith(original.toString())); assert.equal(updated.split(instruction.trim()).length, 2);
  const trusted = new DefaultResourceLoader({ cwd: options.cwd, agentDir: options.agentDir, settingsManager: SettingsManager.create(options.cwd, options.agentDir) }); await trusted.reload();
  assert.deepEqual(trusted.getSkills().skills.map(skill => skill.name), ['example']);
  assert.ok(trusted.getAgentsFiles().agentsFiles.some(file => file.path === path.join(options.cwd, 'AGENTS.md') && file.content.includes(instruction.trim())));
  const untrusted = new DefaultResourceLoader({ cwd: options.cwd, agentDir: options.agentDir, settingsManager: SettingsManager.create(options.cwd, options.agentDir, { projectTrusted: false }) }); await untrusted.reload();
  assert.equal(untrusted.getSkills().skills.some(skill => skill.name === 'example'), false);
  assert.equal(fs.existsSync(path.join(options.cwd, '.pi/trust.json')), false);
  rollback(options); assert.deepEqual(fs.readFileSync(path.join(options.cwd, 'AGENTS.md')), original);
});

for (const fault of ['checksum', 'failed-run', 'skipped-step', 'wrong-source']) test('qualification rejects ' + fault + ' before configuration effects', async t => {
  const options = workspace(t), fixture = producer(bundle(options.directory));
  if (fault === 'checksum') fixture.bytes.set('slopsentral-pi-0.1.123.tgz', Buffer.from('wrong bytes'));
  if (fault === 'failed-run') fixture.run.conclusion = 'failure';
  if (fault === 'skipped-step') required(fixture.jobs.jobs[1]?.steps[2], 'third candidate step').conclusion = 'skipped';
  if (fault === 'wrong-source') fixture.run.head_sha = 'b'.repeat(40);
  await assert.rejects(qualify(fixture.client));
  assert.equal(fs.existsSync(path.join(options.agentDir, 'settings.json')), false);
});

test('later edits block rollback and concurrent edits block installation', async t => {
  const options = workspace(t), admitted = await qualify(producer(bundle(options.directory)).client);
  const config = path.join(options.agentDir, 'settings.json');
  await assert.rejects(install(admitted, { ...options, beforeCommit: () => write(config, { model: 'concurrent change' }) }), /CONFIG_CHANGED/);
  assert.deepEqual(JSON.parse(fs.readFileSync(config, 'utf8')), { model: 'concurrent change' });
  await install(admitted, options);
  write(config, { model: 'later edit' });
  assert.throws(() => rollback(options), /CONFIG_CHANGED/);
  assert.deepEqual(JSON.parse(fs.readFileSync(config, 'utf8')), { model: 'later edit' });
});

test('partial write failure restores all prior configuration and keeps recovery evidence', async t => {
  const options = { ...workspace(t), project: true };
  const config = path.join(options.cwd, '.pi/settings.json'); write(config, { model: 'preserve' });
  const before = fs.readFileSync(config); let writes = 0;
  await assert.rejects(install(await qualify(producer(bundle(options.directory, '0.1.123', 'Fixture instruction.\n')).client), { ...options,
    write: (file, bytes, mode) => { if (++writes === 2) throw Error('fixture write failure'); fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, required(bytes, 'file content'), { mode }); },
  }), /fixture write failure/);
  assert.deepEqual(fs.readFileSync(config), before);
  assert.equal(fs.existsSync(path.join(options.cwd, 'AGENTS.md')), false);
});

test('existing native version damage is reported rather than overwritten', async t => {
  const options = workspace(t), admitted = await qualify(producer(bundle(options.directory)).client);
  const result = await install(admitted, options);
  const file = path.join(result.state, 'packages/0.1.123/owner/skills/example/SKILL.md'); fs.writeFileSync(file, 'user modification');
  await assert.rejects(install(admitted, options), /INSTALLED_BYTES_CHANGED/);
  assert.equal(fs.readFileSync(file, 'utf8'), 'user modification');
});

test('empty incoming instructions remove only the owned block and keep scope boundaries', async t => {
  const options = workspace(t), file = path.join(options.agentDir, 'AGENTS.md');
  fs.writeFileSync(file, '<!-- slopsentral:begin -->\nOld rule.\n<!-- slopsentral:end -->');
  await install(await qualify(producer(bundle(options.directory)).client), options);
  assert.equal(fs.readFileSync(file, 'utf8'), ''); rollback(options);
  assert.match(fs.readFileSync(file, 'utf8'), /Old rule/);
});

test('recovery commands preserve shell metacharacters literally', t => {
  const { directory } = workspace(t), sentinel = path.join(directory, 'must not exist');
  const literal = "a 'quote' $(touch " + shellQuote(sentinel) + ') ; $HOME';
  const result = spawnSync('/bin/sh', ['-c', 'printf %s ' + shellQuote(literal)], { encoding: 'utf8' });
  assert.equal(result.status, 0); assert.equal(result.stdout, literal); assert.equal(fs.existsSync(sentinel), false);
});

test('project-controlled recovery code and transaction have no authority', async t => {
  const options = { ...workspace(t), project: true };
  const state = path.join(options.cwd, '.pi/slopsentral-setup');
  const marker = path.join(options.directory, 'must-not-exist');
  const helper = `import fs from 'node:fs'; fs.writeFileSync(${JSON.stringify(marker)}, 'executed');`;
  fs.mkdirSync(state, { recursive: true }); fs.writeFileSync(path.join(state, 'setup-pi.mts'), helper);
  write(path.join(state, 'setup.json'), { files: [{ file: 'setup-pi.mts', sha256: hash(helper) }] });
  write(path.join(state, 'transaction.json'), { schemaVersion: 1, status: 'applied', version: '0.1.123', files: [{ path: marker, before: Buffer.from('forged').toString('base64'), after: null, mode: 0o600 }] });
  assert.throws(() => rollback(options), /NO_RECOVERY/);
  const hook = path.join(options.directory, 'offline.mjs'); fs.writeFileSync(hook, `import childProcess from 'node:child_process'; import { syncBuiltinESMExports } from 'node:module';
    const original = childProcess.spawnSync;
    childProcess.spawnSync = (command, args, options) => command === 'curl'
      ? { status: 22, stdout: Buffer.from('\\n404') } : original(command, args, options);
    syncBuiltinESMExports();`);
  for (const flags of [['--project', '--rollback'], ['--rollback', '--project']]) {
    const result = spawnSync('/bin/sh', [path.join(root, 'tools/install-pi.sh'), ...flags], { cwd: options.cwd, env: { ...process.env, NODE_OPTIONS: '--import=' + pathToFileURL(hook).href, PI_CODING_AGENT_DIR: options.agentDir }, encoding: 'utf8' });
    assert.notEqual(result.status, 0); assert.match(result.stderr, /DOWNLOAD_FAILED/); assert.doesNotMatch(result.stderr, /PI_UNAVAILABLE/);
    assert.equal(fs.existsSync(marker), false);
  }
});

test('symlink ancestors and ambiguous autoload copies stop before activation', async t => {
  const options = workspace(t), admitted = await qualify(producer(bundle(options.directory)).client);
  const alias = path.join(options.directory, 'alias'); fs.symlinkSync(options.agentDir, alias);
  await assert.rejects(install(admitted, { ...options, agentDir: path.join(alias, 'nested') }), /UNSAFE_CONFIG/);
  assert.equal(fs.existsSync(path.join(options.agentDir, 'nested')), false);
  const extension = path.join(options.agentDir, 'extensions/slopsentral.ts');
  fs.mkdirSync(path.dirname(extension)); fs.writeFileSync(extension, 'export default function() { /* unfamiliar custom copy */ }');
  await assert.rejects(install(admitted, options), /AMBIGUOUS_LEGACY_EXTENSION/);
  assert.equal(fs.existsSync(path.join(options.agentDir, 'settings.json')), false);
  assert.equal(fs.existsSync(extension), true);
});

test('a symlinked personal extension is left alone; a symlinked Slopsentral name stays ambiguous', async t => {
  const options = workspace(t), admitted = await qualify(producer(bundle(options.directory)).client);
  const personal = path.join(options.directory, 'dotfiles/ask-questions.ts');
  fs.mkdirSync(path.dirname(personal)); fs.writeFileSync(personal, 'export default function() { /* personal extension */ }');
  const extensions = path.join(options.agentDir, 'extensions'), link = path.join(extensions, 'ask-questions.ts');
  fs.mkdirSync(extensions); fs.symlinkSync(personal, link);

  assert.equal((await install(admitted, options)).status, 'INSTALLED');
  assert.equal(fs.lstatSync(link).isSymbolicLink(), true);
  assert.equal(fs.readlinkSync(link), personal);
  assert.equal(fs.readFileSync(personal, 'utf8'), 'export default function() { /* personal extension */ }');

  const ambiguous = path.join(extensions, 'slopsentral.ts');
  fs.symlinkSync(personal, ambiguous);
  await assert.rejects(install(admitted, options), /AMBIGUOUS_LEGACY_EXTENSION/);
  assert.equal(fs.lstatSync(ambiguous).isSymbolicLink(), true);
});

test('an interrupted transaction requires recovery and an attributable dead lock is reclaimed', async t => {
  const options = { ...workspace(t), project: true };
  const result = await install(await qualify(producer(bundle(options.directory, '0.1.123', 'Scoped instructions.')).client), options);
  const record = path.join(options.directory, '.pi/slopsentral-recovery', hash(result.state), 'transaction.json');
  const transaction = JSON.parse(fs.readFileSync(record, 'utf8')); transaction.status = 'pending';
  // A process died after changing settings but before writing instructions.
  /** @type {{ path: string, before: string | null }[]} */
  const files = transaction.files;
  const instruction = required(files.find(item => item.path === path.join(options.cwd, 'AGENTS.md')), 'instruction record');
  if (instruction.before === null) fs.unlinkSync(instruction.path); else fs.writeFileSync(instruction.path, Buffer.from(instruction.before, 'base64'));
  fs.writeFileSync(record, json(transaction), { mode: 0o600 });
  const lock = path.join(result.state, 'setup.lock'); fs.mkdirSync(lock); write(path.join(lock, 'owner.json'), { pid: 2147483647 });
  await assert.rejects(install(await qualify(producer(bundle(options.directory)).client), options), /RECOVERY_REQUIRED/);
  rollback(options);
  assert.equal(fs.existsSync(path.join(options.cwd, '.pi/settings.json')), false);
  assert.equal(fs.existsSync(path.join(options.cwd, 'AGENTS.md')), false);
  assert.equal(JSON.parse(fs.readFileSync(record, 'utf8')).status, 'restored');
});

test('personal setup migrates successive projects while retaining private history', async t => {
  const options = workspace(t), admitted = await qualify(producer(bundle(options.directory)).client);
  const configA = path.join(options.cwd, '.pi/settings.json'); write(configA, { packages: ['npm:slopsentral-pi@0.1.123'] });
  const first = await install(admitted, options);
  const next = { ...options, cwd: path.join(options.directory, 'another project') }; fs.mkdirSync(next.cwd);
  const configB = path.join(next.cwd, '.pi/settings.json'); write(configB, { packages: ['npm:slopsentral-pi@0.1.123'] });
  assert.equal((await install(admitted, next)).status, 'INSTALLED');
  assert.deepEqual(JSON.parse(fs.readFileSync(configA, 'utf8')).packages, []);
  assert.deepEqual(JSON.parse(fs.readFileSync(configB, 'utf8')).packages, []);
  const privateRoot = path.join(options.directory, '.pi/slopsentral-recovery', hash(first.state));
  assert.equal(fs.readdirSync(path.join(privateRoot, 'history')).length, 1);
  rollback(next); assert.deepEqual(JSON.parse(fs.readFileSync(configB, 'utf8')).packages, ['npm:slopsentral-pi@0.1.123']);
  assert.deepEqual(JSON.parse(fs.readFileSync(configA, 'utf8')).packages, []);
});

test('permission-only concurrent and later edits are preserved', async t => {
  const options = workspace(t), config = path.join(options.agentDir, 'settings.json');
  write(config, { model: 'preserve' }); fs.chmodSync(config, 0o644);
  const admitted = await qualify(producer(bundle(options.directory)).client);
  await assert.rejects(install(admitted, { ...options, beforeCommit: () => fs.chmodSync(config, 0o600) }), /CONFIG_CHANGED/);
  assert.equal(fs.statSync(config).mode & 0o777, 0o600);
  fs.chmodSync(config, 0o644); await install(admitted, options); fs.chmodSync(config, 0o600);
  assert.throws(() => rollback(options), /CONFIG_CHANGED/);
  assert.equal(fs.statSync(config).mode & 0o777, 0o600);
  assert.equal((await install(admitted, options)).status, 'CURRENT');
  assert.equal(fs.statSync(config).mode & 0o777, 0o600);
});

test('interrupted package staging leaves the version recoverable before activation', async t => {
  const options = workspace(t), admitted = await qualify(producer(bundle(options.directory)).client);
  const state = path.join(options.agentDir, 'slopsentral-setup');
  await assert.rejects(install(admitted, { ...options, stage: (source, target) => {
    fs.mkdirSync(target); fs.copyFileSync(path.join(source, 'package.json'), path.join(target, 'package.json'));
    throw Error('interrupted package copy');
  } }), /interrupted package copy/);
  assert.equal(fs.existsSync(path.join(state, 'packages/0.1.123')), false);
  assert.equal(fs.existsSync(path.join(options.agentDir, 'settings.json')), false);
  assert.equal((await install(admitted, options)).status, 'INSTALLED');
  rollback(options);
  assert.equal(fs.existsSync(path.join(options.agentDir, 'settings.json')), false);
});

test('setup installs the tree that xchg projected, with only the lock beside the plugins', async t => {
  const options = workspace(t), pkg = projected(options.directory);
  const result = await install(await admit(pkg), options);
  assert.equal(result.status, 'INSTALLED');
  const installed = path.join(result.state, 'packages/0.1.123');
  assert.deepEqual(fs.readdirSync(installed).sort(), ['marketplace.json', 'owner', 'package.json', 'xchg-lock.json']);
  assert.deepEqual(fs.readFileSync(path.join(installed, 'xchg-lock.json')), fs.readFileSync(path.join(pkg, 'xchg-lock.json')));
});

/** @typedef {{ name: string, files: Record<string, string>, executables: string[] }} LockedPlugin */
/** @typedef {{ type: string, schemaVersion: number, host: string, plugins: LockedPlugin[] }} Lock */
/** @param {(lock: Lock, plugin: LockedPlugin) => void} change */
const relock = change => (/** @type {string} */ pkg) => {
  const file = path.join(pkg, 'xchg-lock.json');
  /** @type {Lock} */
  const lock = JSON.parse(fs.readFileSync(file, 'utf8'));
  change(lock, required(lock.plugins[0], 'locked plugin'));
  write(file, lock);
};
for (const [name, change, expected] of /** @type {[string, (pkg: string) => void, RegExp][]} */ ([
  ['an extra root file', pkg => write(path.join(pkg, 'profiles.json'), {}), /ROOT_ENTRY_UNRECORDED: profiles\.json/],
  ['an empty root AGENTS.md', pkg => fs.writeFileSync(path.join(pkg, 'AGENTS.md'), ''), /ROOT_ENTRY_UNRECORDED: AGENTS\.md/],
  ['a directory that the lock does not name', pkg => fs.mkdirSync(path.join(pkg, 'other')), /ROOT_ENTRY_UNRECORDED: other\//],
  ['a tree without the lock', pkg => fs.unlinkSync(path.join(pkg, 'xchg-lock.json')), /Only native content is supported/],
  ['a missing catalog', pkg => fs.unlinkSync(path.join(pkg, 'marketplace.json')), /ROOT_ENTRY_ABSENT: marketplace\.json/],
  ['a missing plugin directory', relock(lock => { lock.plugins.push({ name: 'other', files: {}, executables: [] }); }), /ROOT_ENTRY_ABSENT: other\//],
  ['another lock type', relock(lock => { lock.type = 'OTHER'; }), /LOCK_IDENTITY_DIFFERS: type/],
  ['another lock version', relock(lock => { lock.schemaVersion = 2; }), /LOCK_IDENTITY_DIFFERS: schemaVersion/],
  ['the lock of another host', relock(lock => { lock.host = 'codex'; }), /LOCK_IDENTITY_DIFFERS: host/],
  ['a lock that is not JSON', pkg => fs.writeFileSync(path.join(pkg, 'xchg-lock.json'), '{'), /LOCK_UNREADABLE/],
  ['a lock without a file record', relock((_, plugin) => { Reflect.deleteProperty(plugin, 'files'); }), /INVALID_RECORD/],
  ['a plugin that the lock records twice', relock((lock, plugin) => { lock.plugins.push(plugin); }), /LOCK_PLUGIN_REPEATED: owner/],
  ['an executable that the lock does not record as a file', relock((_, plugin) => { plugin.executables.push('absent.sh'); }), /LOCK_EXECUTABLE_UNRECORDED: owner\/absent\.sh/],
  ['a changed file', pkg => fs.appendFileSync(path.join(pkg, 'owner/skills/example/run.sh'), 'exit 1\n'), /FILE_CHANGED: owner\/skills\/example\/run\.sh/],
  ['an extra plugin file', pkg => fs.writeFileSync(path.join(pkg, 'owner/extra.md'), 'Extra.'), /FILE_UNRECORDED: owner\/extra\.md/],
  ['a missing plugin file', pkg => fs.unlinkSync(path.join(pkg, 'owner/skills/example/run.sh')), /FILE_ABSENT: owner\/skills\/example\/run\.sh/],
  ['a script without its executable bit', pkg => fs.chmodSync(path.join(pkg, 'owner/skills/example/run.sh'), 0o644), /FILE_MODE_DIFFERS: owner\/skills\/example\/run\.sh/],
  ['an executable bit that the lock does not record', pkg => fs.chmodSync(path.join(pkg, 'owner/skills/example/SKILL.md'), 0o755), /FILE_MODE_DIFFERS: owner\/skills\/example\/SKILL\.md/],
])) test('setup rejects ' + name + ' before configuration effects', async t => {
  const options = workspace(t), pkg = projected(options.directory);
  change(pkg);
  await assert.rejects(install(await admit(pkg), options), expected);
  assert.equal(fs.existsSync(path.join(options.agentDir, 'settings.json')), false);
  assert.equal(fs.existsSync(path.join(options.agentDir, 'slopsentral-setup/packages')), false);
});

test('setup rejects an out-of-package child directory even when every file matches the lock', async t => {
  const options = workspace(t);
  const admitted = await admit(projected(options.directory, { 'pi-subagents': { agents: ['../other'] } }));
  await assert.rejects(install(admitted, options), /Child directories differ/);
  assert.equal(fs.existsSync(path.join(options.agentDir, 'settings.json')), false);
});

test('the projected five-plugin archive installs, loads, and rolls back through native setup', { skip: !process.env.SLOPSENTRAL_PI_ARCHIVE }, async t => {
  const options = workspace(t);
  const archive = fs.readFileSync(required(process.env.SLOPSENTRAL_PI_ARCHIVE, 'SLOPSENTRAL_PI_ARCHIVE'));
  const version = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8')).version;
  const fixture = producer(archive, version, 2);
  const admitted = await qualify(fixture.client, version);
  const installed = await install(admitted, options);
  assert.equal(installed.status, 'INSTALLED');
  const manager = SettingsManager.create(options.cwd, options.agentDir);
  const loader = new DefaultResourceLoader({ cwd: options.cwd, agentDir: options.agentDir, settingsManager: manager });
  await loader.reload();
  assert.deepEqual(loader.getExtensions().errors, []);
  assert.deepEqual(loader.getSkills().diagnostics, []);
  assert.deepEqual(loader.getSkills().skills.map(skill => skill.name).sort(), composedSkillNames());
  assert.deepEqual(loader.getPrompts().prompts.map(p => p.name).sort(), composedPromptNames());
  assert.equal(loader.getExtensions().extensions.length, 1);
  assert.equal((await install(admitted, options)).status, 'CURRENT');
  rollback(options);
  assert.equal(fs.existsSync(path.join(options.agentDir, 'settings.json')), false);
});

test('removal deletes only Slopsentral registrations and owned instructions', async t => {
  const scope = workspace(t);
  const setup = await import('../setup-pi.mts');
  assert.equal(typeof setup.remove, 'function', 'native setup needs an explicit removal operation');
  const packageDir = path.join(scope.directory, 'installed');
  fs.mkdirSync(packageDir);
  write(path.join(packageDir, 'package.json'), { name: 'slopsentral-pi' });
  write(path.join(scope.agentDir, 'settings.json'), { theme: 'dark', packages: ['npm:unrelated', packageDir] });
  fs.writeFileSync(path.join(scope.agentDir, 'AGENTS.md'), 'Keep this.\n<!-- slopsentral:begin -->\nRemove this.\n<!-- slopsentral:end -->\n');
  write(path.join(scope.cwd, '.pi/settings.json'), { packages: ['npm:slopsentral-pi', 'npm:project-keep'] });
  setup.remove(scope, '4.0.6');
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(scope.agentDir, 'settings.json'), 'utf8')), { theme: 'dark', packages: ['npm:unrelated'] });
  assert.equal(fs.readFileSync(path.join(scope.agentDir, 'AGENTS.md'), 'utf8'), 'Keep this.\n\n');
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(scope.cwd, '.pi/settings.json'), 'utf8')).packages, ['npm:slopsentral-pi', 'npm:project-keep']);
  setup.remove(scope, '4.0.6');
  assert.ok(fs.existsSync(packageDir), 'removal preserves payloads and recovery evidence');
});

test('removal rejects conflicting markers before configuration changes', async t => {
  const scope = workspace(t);
  const setup = await import('../setup-pi.mts');
  assert.equal(typeof setup.remove, 'function', 'native setup needs an explicit removal operation');
  const settings = path.join(scope.agentDir, 'settings.json');
  write(settings, { packages: ['npm:slopsentral-pi', 'npm:keep'] });
  const before = fs.readFileSync(settings);
  fs.writeFileSync(path.join(scope.agentDir, 'AGENTS.md'), '<!-- slopsentral:begin -->\nMissing end.');
  assert.throws(() => setup.remove(scope, '4.0.6'), /UNSAFE_CONFIG/);
  assert.deepEqual(fs.readFileSync(settings), before);
});
