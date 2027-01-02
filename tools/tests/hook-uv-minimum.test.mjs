import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

const root = path.resolve(import.meta.dirname, '../..');
const plugin = path.join(root, 'source');
const hooks = path.join(plugin, 'hooks');
/** @type {readonly { event: string, command: string }[]} */
const bindings = fs.readdirSync(hooks).filter(name => name.endsWith('.hook.json')).sort()
  .flatMap(name => JSON.parse(fs.readFileSync(path.join(hooks, name), 'utf8')).bindings.bindings);
const uv = execFileSync('uv', ['run', '--locked', '--script', path.join(root, 'tools/tests/fixtures/uv-hook-minimum.py')],
  { encoding: 'utf8', timeout: 60000 }).trim();
const python = execFileSync('uv', ['python', 'find', '--system', '--no-python-downloads', '>=3.12,<3.14'], { encoding: 'utf8' }).trim();

test('the oldest uv of the hooks is the one in their headers', () => {
  const version = /^uv (\d+\.\d+\.\d+)/.exec(execFileSync(uv, ['--version'], { encoding: 'utf8' }))?.[1];
  assert.equal(version, '0.11.32');
  const scripts = new Set(bindings.map(({ command }) => /\/(hooks\/[A-Za-z0-9_.-]+)"/.exec(command)?.[1] ?? ''));
  assert.equal(scripts.size, 3);
  for (const script of scripts) {
    assert.ok(fs.readFileSync(path.join(plugin, script), 'utf8').includes(`\n# required-version = ">=${version}"\n`), script);
  }
});

for (const { event, command } of bindings) {
  test(`uv 0.11.32 starts ${event}: ${command.replace(/^.*\/hooks\//, '').replace('"', '')}`, t => {
    const home = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'hook uv minimum ')));
    t.after(() => fs.rmSync(home, { recursive: true, force: true }));
    const bin = path.join(home, 'bin');
    fs.mkdirSync(bin);
    fs.symlinkSync(uv, path.join(bin, 'uv'));
    fs.symlinkSync(fs.realpathSync(python), path.join(bin, 'python3'));
    const input = JSON.stringify(event === 'SESSION_START'
      ? { hook_event_name: 'SessionStart', session_id: 'fixture', cwd: home, source: 'startup', transcript_path: path.join(home, 'transcript.jsonl') }
      : { hook_event_name: 'PreToolUse', session_id: 'fixture', cwd: home, tool_name: 'Bash', tool_input: { command: 'true' } });
    const result = spawnSync('/bin/sh', ['-c', command], { cwd: home, input, encoding: 'utf8', timeout: 60000,
      env: { HOME: home, TMPDIR: home, PATH: bin, XCHG_PLUGIN_ROOT: plugin,
        UV_OFFLINE: '1', UV_PYTHON_DOWNLOADS: 'never', PYTHONDONTWRITEBYTECODE: '1' } });
    assert.equal(result.status, 0, result.stderr);
    // The guards answer nothing when they let a call pass.
    if (event === 'SESSION_START') assert.match(JSON.parse(result.stdout).hookSpecificOutput.additionalContext, /^# Agent Conduct$/m);
    else assert.equal(result.stdout, '');
  });
}
