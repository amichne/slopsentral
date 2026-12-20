import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { project } from '../project-marketplaces.mjs';
import { composedPromptNames, composedSkillNames, pluginPromptNames, pluginSkillNames } from './fixtures/composed-skills.mjs';
import { DefaultResourceLoader, SettingsManager } from '@earendil-works/pi-coding-agent';

const root = path.resolve(import.meta.dirname, '../..');
test('all five plugins load native skills, agent prompts, and hook adapters without duplicate skills', { skip: !process.env.PKL_BIN }, async t => {
  const directory = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'pi-plugin-contract-')));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const oldHome = process.env.HOME;
  process.env.HOME = directory;
  t.after(() => { if (oldHome === undefined) delete process.env.HOME; else process.env.HOME = oldHome; });
  const out = path.join(directory, 'projection');
  const result = project({ source: root, harness: 'pi', out });
  assert.equal(result.plugins, 5);
  const pkg = path.join(out, '.pi/slopsentral');
  const manifest = JSON.parse(fs.readFileSync(path.join(pkg, 'package.json')));
  assert.deepEqual(manifest.pi.skills.map(skill => path.basename(skill)).sort(), composedSkillNames());
  assert.deepEqual(manifest.pi.prompts.map(file => path.basename(file, '.md')).sort(), composedPromptNames());
  assert.equal(manifest.pi.extensions.length, 1);
  assert.deepEqual(manifest['pi-subagents'], { agents: ['./software-engineering/subagents'] });
  const software = path.join(pkg, 'software-engineering');
  const plugin = JSON.parse(fs.readFileSync(path.join(software, 'package.json')));
  assert.deepEqual(plugin['pi-subagents'], { agents: ['./subagents'] });
  const roles = ['impact-scout', 'proof-reviewer', 'slice-owner'];
  assert.deepEqual(fs.readdirSync(path.join(software, 'subagents')).sort(), roles.map(role => role + '.md'));
  for (const role of roles) {
    const profile = fs.readFileSync(path.join(software, 'subagents', role + '.md'), 'utf8');
    const prompt = fs.readFileSync(path.join(software, 'prompts', 'slopsentral-' + role + '.md'), 'utf8');
    assert.equal(profile.split('\n---\n')[1], prompt.split('\n---\n')[1]);
    assert.ok(profile.includes('\nname: ' + role + '\n'));
    assert.match(profile, /^allowNestedSubagents: false$/m);
    if (role === 'slice-owner') {
      assert.match(profile, /^acceptanceRole: writer$/m);
      assert.match(profile, /^tools: read, grep, find, ls, edit, write, bash$/m);
    } else {
      assert.match(profile, /^acceptanceRole: read-only$/m);
      assert.match(profile, /^tools: read, grep, find, ls$/m);
    }
  }
  const agentDir = path.join(directory, 'agent');
  const cwd = path.join(directory, 'project');
  fs.mkdirSync(agentDir); fs.mkdirSync(cwd);
  const loader = new DefaultResourceLoader({ cwd, agentDir, settingsManager: SettingsManager.inMemory({ packages: [pkg] }) });
  await loader.reload();
  assert.deepEqual(loader.getSkills().diagnostics, []);
  assert.deepEqual(loader.getExtensions().errors, []);
  assert.deepEqual(loader.getSkills().skills.map(skill => skill.name).sort(), composedSkillNames());
  assert.deepEqual(loader.getPrompts().prompts.map(p => p.name).sort(), composedPromptNames());
  assert.equal(loader.getExtensions().extensions.length, 1);
  for (const [name, extensions] of [
    ['software-engineering', 1], ['kotlin-engineering', 0],
    ['intellij-plugin-development', 0], ['repository-knowledge', 0], ['developer-tooling', 0],
  ]) {
    const selected = new DefaultResourceLoader({ cwd, agentDir, settingsManager: SettingsManager.inMemory({ packages: [path.join(pkg, name)] }) });
    await selected.reload();
    assert.deepEqual(selected.getExtensions().errors, [], name);
    assert.deepEqual(selected.getSkills().diagnostics, [], name);
    assert.deepEqual(selected.getSkills().skills.map(skill => skill.name).sort(), pluginSkillNames(name), name);
    assert.deepEqual(selected.getPrompts().prompts.map(p => p.name).sort(), pluginPromptNames(name), name);
    assert.equal(selected.getExtensions().extensions.length, extensions, name);
  }
});
