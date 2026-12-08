import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { createAgentSession, DefaultResourceLoader, ModelRuntime, SessionManager, SettingsManager } from '@earendil-works/pi-coding-agent';
import { prepareHookRuntime } from '../setup-pi.mts';
import { composedSkillNames } from './fixtures/composed-skills.mjs';

const root = path.resolve(import.meta.dirname, '../..');
for (const managed of [false, true]) test(`native Pi loads adapters with agent conduct and runs an enabled hook (${managed ? 'private runtime' : 'external runtime'})`, {
  skip: !process.env.SLOPSENTRAL_PI_PACKAGE && !process.env.PKL_BIN,
}, async t => {
  const directory = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'pi-native-default-')));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const previousHome = process.env.HOME;
  process.env.HOME = directory;
  t.after(() => { if (previousHome === undefined) delete process.env.HOME; else process.env.HOME = previousHome; });
  // The user's private instructions come from HOME alone in this fixture.
  for (const name of ['XDG_CONFIG_HOME', 'SLOPSENTRAL_USER_INSTRUCTIONS']) {
    const previous = process.env[name];
    delete process.env[name];
    t.after(() => { if (previous !== undefined) process.env[name] = previous; });
  }
  fs.mkdirSync(path.join(directory, '.config/slopsentral'), { recursive: true });
  fs.writeFileSync(path.join(directory, '.config/slopsentral/instructions.md'), 'Fixture personal rule.\n');
  let pkg = process.env.SLOPSENTRAL_PI_PACKAGE;
  if (!pkg) {
    const out = path.join(directory, 'projection');
    execFileSync('python3', ['tools/project_marketplaces.py', '--source', root, '--harness', 'pi', '--out', out], { cwd: root });
    pkg = path.join(out, '.pi/slopsentral');
  }
  if (process.env.SLOPSENTRAL_PI_PACKAGE) {
    const privatePackage = path.join(directory, 'package');
    fs.cpSync(pkg, privatePackage, { recursive: true });
    pkg = privatePackage;
  }
  let python;
  if (managed) {
    const state = path.join(directory, 'slopsentral-setup');
    const runtime = path.join(directory, '.pi', 'slopsentral-hook-runtime');
    python = await prepareHookRuntime(runtime);
    assert.equal(await prepareHookRuntime(runtime, () => assert.fail('A current runtime must not download again')), python);
    const destination = path.join(state, 'packages', 'fixture');
    fs.mkdirSync(path.dirname(destination), { recursive: true });
    fs.renameSync(pkg, destination);
    pkg = destination;
  }
  const manifest = JSON.parse(fs.readFileSync(path.join(pkg, 'package.json')));
  assert.deepEqual(manifest.pi.skills.map(skill => path.basename(skill)).sort(), composedSkillNames());
  assert.equal(manifest.pi.extensions.length, 2);
  assert.equal(manifest.peerDependencies, undefined);
  const agentDir = path.join(directory, 'agent');
  const cwd = path.join(directory, 'project');
  fs.mkdirSync(cwd);
  fs.mkdirSync(agentDir);
  execFileSync('git', ['init', '-q', cwd]);
  fs.writeFileSync(path.join(cwd, 'AGENTS.md'), 'Use the repository instructions.\n');
  fs.writeFileSync(path.join(cwd, 'example.py'), 'value = 1\n');
  execFileSync('git', ['-C', cwd, 'add', '.']);
  execFileSync('git', ['-C', cwd, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.com', 'commit', '-qm', 'fixture']);
  const previousAgentDir = process.env.PI_CODING_AGENT_DIR;
  process.env.PI_CODING_AGENT_DIR = agentDir;
  t.after(() => { if (previousAgentDir === undefined) delete process.env.PI_CODING_AGENT_DIR; else process.env.PI_CODING_AGENT_DIR = previousAgentDir; });
  fs.writeFileSync(path.join(agentDir, 'AGENTS.md'), 'Pi global instructions.\n');
  const settingsManager = SettingsManager.inMemory({ packages: [pkg] });
  const resourceLoader = new DefaultResourceLoader({ cwd, agentDir, settingsManager });
  await resourceLoader.reload();
  assert.deepEqual(resourceLoader.getSkills().skills.map(skill => skill.name).sort(), composedSkillNames());
  assert.deepEqual(resourceLoader.getSkills().diagnostics, []);
  assert.deepEqual(resourceLoader.getExtensions().errors, []);
  assert.equal(resourceLoader.getExtensions().extensions.filter(e => e.path.startsWith(pkg)).length, 2);
  const modelRuntime = await ModelRuntime.create({ authPath: path.join(agentDir, 'auth.json'), modelsPath: null,
    modelsStorePath: path.join(agentDir, 'models-cache.json'), allowModelNetwork: false, refreshOnCreate: false });
  const { session } = await createAgentSession({ cwd, agentDir, settingsManager, resourceLoader, modelRuntime,
    sessionManager: SessionManager.inMemory(cwd) });
  t.after(() => session.dispose());
  await session.bindExtensions({ mode: 'print', onError: error => assert.fail(error.message) });
  assert.equal(session.extensionRunner.getRegisteredCommands().some(c => c.name.startsWith('slopsentral')), false);
  assert.equal(session.getActiveToolNames().some(name => name.startsWith('slopsentral')), false);
  assert.equal([...session.extensionRunner.getFlags().keys()].some(name => name.startsWith('slopsentral')), false);
  const runner = session.extensionRunner;
  if (managed) {
    const previousPath = process.env.PATH;
    const bin = path.join(directory, 'runtime-bin');
    fs.mkdirSync(bin);
    fs.symlinkSync('/usr/bin/git', path.join(bin, 'git'));
    process.env.PATH = bin;
    t.after(() => { if (previousPath === undefined) delete process.env.PATH; else process.env.PATH = previousPath; });
  }
  assert.equal(runner.getRegisteredCommands().filter(command => command.name === 'hooks').length, 1);
  assert.deepEqual(runner.getCommandDiagnostics(), []);
  const prompt = () => runner.emitBeforeAgentStart({ messageType: 'user', prompt: 'Examine the fixture.' }, { cwd });
  const read = id => runner.emitToolCall({ type: 'tool_call', toolCallId: id, toolName: 'read', input: { path: 'example.py' } });
  const context = () => ({ contextEntries: [], contextMessages: [], llmMessages: [], pendingMessages: [], canContinue: true });
  const settled = () => runner.emitBoundary({ type: 'agent_before_settle', outcome: 'completed' }, context);
  const settingsFile = path.join(agentDir, 'slopsentral-hooks.json');
  const emptyBin = path.join(directory, 'empty-bin');
  fs.mkdirSync(emptyBin);

  // With no settings, only hooks declared automatic run, and their failure blocks no tool.
  // Agent conduct and the user's instructions load in process, as Claude Code and Codex
  // receive them at SessionStart.
  const availablePath = process.env.PATH;
  process.env.PATH = emptyBin;
  try {
    const start = await prompt();
    const system = start?.systemPromptOptions?.forceSystemPrompt ?? '';
    assert.match(system, /# Agent Conduct\n/);
    assert.match(system, /## User instructions\n\nFixture personal rule\./);
    assert.doesNotMatch(system, /# Engineering Baseline/);
    assert.equal(await read('default-off'), undefined);
    const quiet = await settled();
    assert.deepEqual(quiet.entries, []);
    assert.equal(quiet.continue, false);
    assert.equal(fs.existsSync(settingsFile), false);
  } finally {
    if (availablePath === undefined) delete process.env.PATH; else process.env.PATH = availablePath;
  }
  fs.writeFileSync(settingsFile, JSON.stringify({
    schemaVersion: 2, enabled: ['repository-knowledge/code-knowledge-drift'],
  }));

  // Resource discovery alone does not prove that installed hooks can run.
  // Hide every host runtime; Pi itself remains loaded in this process.
  if (!managed) {
    const previousPath = process.env.PATH;
    process.env.PATH = emptyBin;
    try {
      await prompt();
      assert.match(JSON.stringify((await settled()).entries), /HOOK_EXIT_127/);
    } finally {
      if (previousPath === undefined) delete process.env.PATH; else process.env.PATH = previousPath;
    }
  }
  // Break a real bundled script after discovery and require a later request to
  // establish admission again, without reloading the extension or the session.
  const hookScript = path.join(pkg, 'repository-knowledge/hooks/code-knowledge-drift.py');
  fs.renameSync(hookScript, hookScript + '.fixture-backup');
  try {
    await prompt();
    const reason = managed ? /HOOK_SCRIPT_UNAVAILABLE/ : /HOOK_EXIT_2/;
    assert.match(JSON.stringify((await settled()).entries), reason);
  } finally {
    fs.renameSync(hookScript + '.fixture-backup', hookScript);
  }
  const start = await prompt();
  assert.doesNotMatch(start?.systemPromptOptions?.forceSystemPrompt ?? '', /# Engineering Baseline/);
  assert.deepEqual(fs.readdirSync(path.join(pkg, 'software-engineering/instructions')).sort(),
    ['agent-conduct.md', 'context.json', 'type-driven-design.md']);
  assert.equal(await read('read-1'), undefined);
  // The restored hook runs: an advisory drift report reaches the session without blocking it.
  const advisory = await settled();
  assert.equal(advisory.continue, false);
  assert.match(JSON.stringify(advisory.entries), /knowledge-drift: stage=documents/);
  t.diagnostic('Native Pi: all composed skills, two adapters, agent conduct in process, an enabled Stop hook run, broken and restored, no model request.');
});
