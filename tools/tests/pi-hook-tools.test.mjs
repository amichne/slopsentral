import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

const root = path.resolve(import.meta.dirname, '../..');
const setup = path.join(root, 'tools/setup-pi.mts');
/** @param {string} program */
const resolved = program => fs.realpathSync(execFileSync('/bin/sh', ['-c', 'command -v ' + program], { encoding: 'utf8' }).trim());

const [command] = JSON.parse(fs.readFileSync(path.join(root, 'source/hooks/skill-route.hook.json'), 'utf8')).bindings.bindings
  .map((/** @type {{ command: string }} */ binding) => binding.command);

/**
 * What the project or the environment holds, and whether the hooks start.
 * @type {readonly [string, Record<string, string>, Record<string, string>, boolean][]}
 */
const cases = [
  ['no settings', {}, {}, true],
  ['a uv.toml that uv cannot read', { 'uv.toml': 'bad = = 1\n' }, {}, true],
  ['a uv.toml that wants only a managed Python', { 'uv.toml': 'python-preference = "only-managed"\n' }, {}, true],
  ['a uv.toml that excludes new packages', { 'uv.toml': 'exclude-newer = "2026-01-01T00:00:00Z"\n' }, {}, true],
  ['UV_EXCLUDE_NEWER', {}, { UV_EXCLUDE_NEWER: '2026-01-01T00:00:00Z' }, true],
  ['another version of uv', { 'pyproject.toml': '[project]\nname = "x"\nversion = "0"\n[tool.uv]\nrequired-version = "<0.12"\n' }, {}, true],
  ['another version of Python', { '.python-version': '3.11\n' }, {}, true],
  ['an absent Python in UV_PYTHON', {}, { UV_PYTHON: '3.7' }, false],
];

for (const [name, files, variables, starts] of cases) for (const project of [true, false]) {
  test(`setup accepts uv only when a hook starts: ${name}${project ? ', --project' : ''}`, { timeout: 120000 }, t => {
    const home = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'pi hook tools ')));
    t.after(() => fs.rmSync(home, { recursive: true, force: true }));
    const bin = path.join(home, 'bin'), cwd = path.join(home, 'project'), agentDir = path.join(home, 'agent');
    for (const folder of [bin, cwd, path.join(home, 'tmp')]) fs.mkdirSync(folder);
    for (const [file, text] of Object.entries(files)) fs.writeFileSync(path.join(cwd, file), text);
    const python = execFileSync(resolved('uv'), ['python', 'find', '--system', '--no-python-downloads', '>=3.12,<3.14'], { cwd: home, encoding: 'utf8' }).trim();
    fs.symlinkSync(resolved('uv'), path.join(bin, 'uv'));
    fs.symlinkSync(fs.realpathSync(python), path.join(bin, 'python3'));
    fs.writeFileSync(path.join(bin, 'pi'), '#!/bin/sh\necho 1.3.0\n', { mode: 0o700 });
    const env = { HOME: home, TMPDIR: path.join(home, 'tmp'), PATH: bin, PI_CODING_AGENT_DIR: agentDir, UV_PYTHON_DOWNLOADS: 'never', UV_OFFLINE: '1', ...variables };
    const options = { cwd, env, encoding: /** @type {const} */ ('utf8'), input: '{}', timeout: 60000 };

    // `curl` is not on PATH, so an accepted setup ends at its first request.
    const answer = spawnSync(process.execPath, [setup, ...(project ? ['--project'] : [])], options);
    assert.equal(answer.status, 1, answer.stderr);
    assert.equal(fs.existsSync(agentDir), false);
    assert.deepEqual(fs.readdirSync(cwd).sort(), Object.keys(files).sort());

    const plugin = path.join(project ? path.join(cwd, '.pi') : agentDir, 'slopsentral-setup/packages/0/software-engineering');
    fs.cpSync(path.join(root, 'source/hooks'), path.join(plugin, 'hooks'), { recursive: true });
    const hook = spawnSync('/bin/sh', ['-c', command], { ...options, env: { ...env, XCHG_PLUGIN_ROOT: plugin } });

    assert.equal(hook.status === 0, starts, hook.stderr);
    assert.match(answer.stderr, starts ? /^DOWNLOAD_FAILED: /m : /^HOOK_PYTHON_UNAVAILABLE: /m);
  });
}

for (const project of [true, false]) test(`setup ${project ? 'accepts a Python of the project with' : 'refuses a Python that only the project has without'} --project`, { timeout: 120000 }, t => {
  const home = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'pi hook venv ')));
  t.after(() => fs.rmSync(home, { recursive: true, force: true }));
  const bin = path.join(home, 'bin'), cwd = path.join(home, 'project');
  for (const folder of [bin, cwd]) fs.mkdirSync(folder);
  const uv = resolved('uv');
  execFileSync(uv, ['venv', '--quiet', '--system', '--no-python-downloads', '--python', '>=3.12,<3.14', path.join(cwd, '.venv')], { cwd: home, stdio: 'pipe' });
  fs.symlinkSync(uv, path.join(bin, 'uv'));
  fs.writeFileSync(path.join(bin, 'pi'), '#!/bin/sh\necho 1.3.0\n', { mode: 0o700 });
  const answer = spawnSync(process.execPath, [setup, ...(project ? ['--project'] : [])], { cwd, encoding: 'utf8', timeout: 60000,
    env: { HOME: home, TMPDIR: home, PATH: bin, PI_CODING_AGENT_DIR: path.join(home, 'agent'), UV_OFFLINE: '1' } });
  assert.match(answer.stderr, project ? /^DOWNLOAD_FAILED: /m : /^HOOK_PYTHON_UNAVAILABLE: /m);
});
