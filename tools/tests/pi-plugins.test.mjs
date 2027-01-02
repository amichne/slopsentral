import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { delimitFrontmatter, readAgentFrontmatter } from '../frontmatter.mjs';
import { named, required } from './fixtures/required.mjs';
import { projectPi, root } from './fixtures/projection-source.mjs';
import { composedPromptNames, composedSkillNames, pluginPromptNames, pluginSkillNames } from './fixtures/composed-skills.mjs';
import { DefaultResourceLoader, SettingsManager } from '@earendil-works/pi-coding-agent';

test('all five plugins load native skills, agent prompts, and the extension of xchg without duplicate skills', async t => {
  const directory = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'pi-plugin-contract-')));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  // The projector finds its pinned xchg in the user's cache, so it runs before HOME changes.
  const pkg = projectPi(path.join(directory, 'projection'));
  const oldHome = process.env.HOME;
  process.env.HOME = directory;
  t.after(() => { if (oldHome === undefined) delete process.env.HOME; else process.env.HOME = oldHome; });
  assert.equal(JSON.parse(fs.readFileSync(path.join(pkg, 'marketplace.json'), 'utf8')).plugins.length, 5);
  const manifest = JSON.parse(fs.readFileSync(path.join(pkg, 'package.json'), 'utf8'));
  /** @type {{ skills: string[], prompts: string[] }} */
  const { skills: skillPaths, prompts: promptPaths } = manifest.pi;
  assert.deepEqual(skillPaths.map(skill => path.basename(skill)).sort(), composedSkillNames());
  assert.deepEqual(promptPaths.map(file => path.basename(file, '.md')).sort(), composedPromptNames());
  assert.equal(manifest.pi.extensions.length, 1);
  assert.deepEqual(manifest['pi-subagents'], { agents: ['./software-engineering/subagents'] });
  const software = path.join(pkg, 'software-engineering');
  const plugin = JSON.parse(fs.readFileSync(path.join(software, 'package.json'), 'utf8'));
  assert.deepEqual(plugin['pi-subagents'], { agents: ['./subagents'] });
  const roles = ['delivery-steward', 'impact-scout', 'proof-reviewer', 'slice-owner'];
  const writers = ['delivery-steward', 'slice-owner'];
  assert.deepEqual(fs.readdirSync(path.join(software, 'subagents')).sort(), roles.map(role => role + '.md'));
  /** @type {Record<string, string>} */
  const preloads = {
    'delivery-steward': 'pull-request-lifecycle, github-ci-operations', 'impact-scout': 'semantic-ratchet',
    'proof-reviewer': 'tdd, type-driven-design', 'slice-owner': 'tdd, type-driven-design',
  };
  // xchg writes both files of a role from the authored agent, so no policy file is a source of them.
  /** @type {{ plugins: { name: string, sources: Record<string, string> }[] }} */
  const lock = JSON.parse(fs.readFileSync(path.join(pkg, 'xchg-lock.json'), 'utf8'));
  const { sources } = named(lock.plugins, 'software-engineering');
  assert.deepEqual(Object.keys(sources).filter(file => /^(?:prompts|subagents)\//.test(file)), []);
  for (const role of roles) {
    assert.equal(sources[`agents/${role}.agent.md`], `source/agents/${role}.agent.md`);
    const profile = fs.readFileSync(path.join(software, 'subagents', role + '.md'), 'utf8');
    const prompt = fs.readFileSync(path.join(software, 'prompts', 'slopsentral-' + role + '.md'), 'utf8');
    const body = required(profile.split('\n---\n')[1], `body of ${role}`);
    assert.ok(prompt.split('\n---\n')[1]?.startsWith(body));
    assert.doesNotMatch(body, /\$ARGUMENTS/);
    assert.ok(profile.includes('\nname: ' + role + '\n'));
    assert.match(profile, /^allowNestedSubagents: false$/m);
    assert.match(profile, /^systemPromptMode: append$/m);
    const authored = delimitFrontmatter(fs.readFileSync(path.join(root, 'source/agents', role + '.agent.md'), 'utf8'));
    assert.ok(authored.type === 'FRONTMATTER');
    const description = required(readAgentFrontmatter(authored.text).fields.get('description'), role);
    assert.ok(profile.includes(`\ndescription: ${JSON.stringify(description)}\n`), role);
    // A child of this profile loads the extension, so its edits and commands meet the same hooks.
    assert.ok(profile.includes('\nskills: ' + preloads[role] + '\nsubagentOnlyExtensions: ../xchg/extension.mjs\n---\n'), role);
    if (writers.includes(role)) {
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
  // Exercise the pinned CLI's expansion. The public SDK exposes the loader
  // but not the expansion step, and a listed prompt can still drop its input.
  const { expandPromptTemplate } = await import(new URL('./core/prompt-templates.js',
    import.meta.resolve('@earendil-works/pi-coding-agent')).href);
  for (const name of composedPromptNames()) {
    const command = '/' + name;
    const brief = 'Track T7 at revision a1b2c3. Only inspect src/main.';
    const prompts = loader.getPrompts().prompts;
    const expanded = expandPromptTemplate(command + ' ' + brief, prompts);
    assert.equal(expanded.split(brief).length, 2, name);
    assert.equal(expanded.replace(brief, ''), expandPromptTemplate(command, prompts));
    assert.equal(expanded.includes('track ID'), roles.some(role => command === '/slopsentral-' + role), name);
  }
  assert.equal(loader.getExtensions().extensions.length, 1);
  for (const [name, extensions] of Object.entries({
    'software-engineering': 1, 'kotlin-engineering': 0,
    'intellij-plugin-development': 0, 'repository-knowledge': 0, 'developer-tooling': 0,
  })) {
    const selected = new DefaultResourceLoader({ cwd, agentDir, settingsManager: SettingsManager.inMemory({ packages: [path.join(pkg, name)] }) });
    await selected.reload();
    assert.deepEqual(selected.getExtensions().errors, [], name);
    assert.deepEqual(selected.getSkills().diagnostics, [], name);
    assert.deepEqual(selected.getSkills().skills.map(skill => skill.name).sort(), pluginSkillNames(name), name);
    assert.deepEqual(selected.getPrompts().prompts.map(p => p.name).sort(), pluginPromptNames(name), name);
    assert.equal(selected.getExtensions().extensions.length, extensions, name);
  }
});
