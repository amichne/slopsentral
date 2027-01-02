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

/**
 * What the project or the environment holds, and whether the hooks start: with `--project`, and without it.
 * @type {readonly [string, Record<string, string>, Record<string, string>, boolean, boolean][]}
 */
const cases = [
  ['no settings', {}, {}, true, true],
  ['a uv.toml that uv cannot read', { 'uv.toml': 'bad = = 1\n' }, {}, false, true],
  ['a uv.toml that wants only a managed Python', { 'uv.toml': 'python-preference = "only-managed"\n' }, {}, false, true],
  ['another version of uv', { 'pyproject.toml': '[project]\nname = "x"\nversion = "0"\n[tool.uv]\nrequired-version = "<0.12"\n' }, {}, true, true],
  ['another version of Python', { '.python-version': '3.11\n' }, {}, true, true],
  ['an absent Python in UV_PYTHON', {}, { UV_PYTHON: '3.7' }, false, false],
];

for (const [name, files, variables, inProject, personal] of cases) for (const project of [true, false]) {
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
    const env = { HOME: home, TMPDIR: path.join(home, 'tmp'), PATH: bin, PI_CODING_AGENT_DIR: agentDir, UV_PYTHON_DOWNLOADS: 'never', ...variables };
    const options = { cwd, env, encoding: /** @type {const} */ ('utf8'), input: '{}', timeout: 60000 };

    // `curl` is not on PATH, so an accepted setup ends at its first request.
    const answer = spawnSync(process.execPath, [setup, ...(project ? ['--project'] : [])], options);
    assert.equal(answer.status, 1, answer.stderr);
    assert.equal(fs.existsSync(agentDir) || fs.existsSync(path.join(cwd, '.pi')), false);

    const hooks = path.join(project ? path.join(cwd, '.pi') : agentDir, 'slopsentral-setup/packages/0/software-engineering/hooks');
    fs.cpSync(path.join(root, 'source/hooks'), hooks, { recursive: true });
    const hook = spawnSync(path.join(bin, 'uv'), ['run', '--locked', '--script', path.join(hooks, 'skill-route.py')], options);

    assert.equal(hook.status === 0, project ? inProject : personal, hook.stderr);
    assert.equal(!answer.stderr.startsWith('HOOK_PYTHON_UNAVAILABLE: '), hook.status === 0, answer.stderr + hook.stderr);
  });
}
