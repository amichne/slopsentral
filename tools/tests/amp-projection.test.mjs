import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { required } from './fixtures/required.mjs';
import { project } from '../project-marketplaces.mjs';
import { loadCatalog, pluginClosure } from '../catalog.mjs';

const root = path.resolve(import.meta.dirname, '../..');
const interpreterHint = 'Amp global plugins can lose bundled scripts';

test('Amp registers complete skill packages and supplies canonical instructions without activating foreign hooks', {
  skip: !process.env.PKL_BIN && !process.env.SLOPSENTRAL_AMP_ROOT,
}, async t => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'slopsentral-amp-'));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const projected = process.env.SLOPSENTRAL_AMP_ROOT ?? path.join(
    project({ source: root, harness: 'amp', out: path.join(directory, 'out') }).out, '.amp/plugins');
  const output = path.join(directory, 'consumer/.amp/plugins');
  fs.cpSync(projected, output, { recursive: true });
  const catalog = loadCatalog(root);
  let discovered;
  if (process.env.AMP_BIN) {
    const native = spawnSync(process.env.AMP_BIN, ['skill', 'list', '--json'],
      { cwd: path.resolve(output, '../..'), encoding: 'utf8', timeout: 60_000 });
    assert.equal(native.status, 0, native.stdout + native.stderr);
    discovered = JSON.parse(native.stdout).skills;
  }
  for (const plugin of catalog.plugins) {
    const pluginRoot = path.join(output, plugin.name);
    const refs = [...pluginClosure(catalog, plugin).refs.values()];
    const skills = refs.filter(ref => ref.type === 'SKILL').sort((a, b) => a.name.localeCompare(b.name));
    const instructions = refs.filter(ref => ref.type === 'INSTRUCTION').sort((a, b) => a.name.localeCompare(b.name));
    /** @type {string[]} */
    const registered = [];
    /** @type {Map<string, (event?: object) => Promise<any>>} */
    const handlers = new Map();
    const module = await import(pathToFileURL(path.join(pluginRoot, 'index.js')).href);
    await module.default({
      /** @param {{ path: string }} skill */
      async registerSkill({ path: skillPath }) {
        registered.push(skillPath);
        assert.ok(fs.statSync(path.join(pluginRoot, skillPath, 'SKILL.md')).isFile());
      },
      /**
       * @param {string} event
       * @param {(event?: object) => Promise<any>} handler
       */
      on(event, handler) { handlers.set(event, handler); },
    });
    assert.deepEqual(registered, skills.map(ref => 'skills/' + ref.name));
    const scripted = skills.filter(ref => fs.existsSync(path.join(pluginRoot, 'skills', ref.name, 'scripts')));
    assert.deepEqual([...handlers.keys()], scripted.length ? ['agent.start', 'tool.result'] : ['agent.start']);
    const result = await required(handlers.get('agent.start'), 'agent.start handler')();
    for (const instruction of instructions)
      assert.ok(result.message.content.includes(fs.readFileSync(path.join(root, 'source', instruction.path), 'utf8').trim()));
    assert.ok(!result?.message.content.includes(interpreterHint));
    if (instructions.length) assert.equal(result.message.display, false);
    else assert.equal(result, undefined);
    const skillResult = handlers.get('tool.result');
    const canonical = { content: [{ type: 'text', text: 'Loaded skill body' }] };
    const event = { tool: 'skill', status: 'done', output: canonical };
    for (const ref of skills) {
      const output = await skillResult?.({ ...event, input: { name: plugin.name + ':' + ref.name } });
      if (scripted.includes(ref)) {
        assert.equal(output.status, 'done');
        assert.deepEqual(output.output.content.slice(0, -1), canonical.content);
        assert.equal(output.output.content.at(-1).text.split(interpreterHint).length, 2);
        assert.match(output.output.content.at(-1).text, /uv run --locked --script/);
        assert.match(output.output.content.at(-1).text, /python3/);
        assert.equal(await skillResult?.({ ...event, input: { name: plugin.name + ':' + ref.name }, output: output.output }), undefined);
      } else assert.equal(output, undefined);
    }
    assert.equal(await skillResult?.({ ...event, input: { name: 'foreign:other' } }), undefined);
    const support = JSON.parse(fs.readFileSync(path.join(pluginRoot, 'capabilities.json'), 'utf8'));
    assert.equal(support.skills, 'REGISTERED');
    assert.equal(support.instructions, 'AGENT_START_CONTEXT');
    assert.equal(support.hooks, 'REFERENCE_ONLY');
    assert.equal(support.agents, 'REFERENCE_ONLY');
    assert.equal(support.mcp, 'REFERENCE_ONLY');
    assert.equal(support.profiles, 'UNSUPPORTED');
    assert.equal(fs.existsSync(path.join(pluginRoot, '.codex-plugin')), false);
    assert.equal(fs.existsSync(path.join(pluginRoot, 'AGENTS.md')), false);

    if (process.env.AMP_BIN) {
      const native = spawnSync(process.env.AMP_BIN, ['plugins', 'exec', pluginRoot, 'agent.start', '--data',
        JSON.stringify({ thread: { id: 'T-00000000-0000-0000-0000-000000000000' }, message: 'Adapter check', id: 'check' })],
      { cwd: directory, encoding: 'utf8', timeout: 60_000 });
      assert.equal(native.status, 0, native.stdout + native.stderr);
      assert.doesNotMatch(native.stdout + native.stderr, /Failed to load|Plugin error|Error executing/i);
      assert.ok(!(native.stdout + native.stderr).includes(interpreterHint));
      for (const skill of skills) {
        const qualified = plugin.name + ':' + skill.name;
        /** @type {{ name: string, baseDir: string } | undefined} */
        const loaded = discovered.find((/** @type {{ name: string }} */ item) => item.name === qualified);
        assert.ok(loaded, qualified);
        assert.equal(fs.realpathSync(new URL(loaded.baseDir)), fs.realpathSync(path.join(pluginRoot, 'skills', skill.name)));
      }
    }
  }
  // Global Amp materialization can discard executable bits. Exercise the
  // interpreter commands from skill-load guidance without changing cache modes.
  for (const [relative, interpreter, args] of /** @type {[string, string, string[]][]} */ ([
    ['developer-tooling/skills/pkl-engineering/scripts/pkl_agent', 'uv', ['run', '--locked', '--script']],
    ['software-engineering/skills/issue-tracker-operations/scripts/issue_backend', 'python3', []],
  ])) {
    const script = path.join(output, relative);
    const skill = fs.readFileSync(path.resolve(path.dirname(script), '../SKILL.md'), 'utf8');
    assert.ok(!skill.includes(interpreterHint), 'canonical package bytes exclude the Amp guidance');
    fs.chmodSync(script, 0o644);
    const direct = spawnSync(script, ['--help'], { cwd: directory, encoding: 'utf8' });
    assert.ok(direct.error && 'code' in direct.error);
    assert.equal(direct.error.code, 'EACCES');
    const interpreted = spawnSync(interpreter, [...args, script, '--help'],
      { cwd: directory, encoding: 'utf8', timeout: 60_000 });
    assert.equal(interpreted.status, 0, interpreted.stdout + interpreted.stderr);
    assert.match(interpreted.stdout, /usage:/i);
    assert.equal(fs.statSync(script).mode & 0o777, 0o644);
  }
});
