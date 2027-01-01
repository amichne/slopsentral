// Shared fixtures for the projection tests: the checkout, a disposable source tree, and a fake evaluator.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import { project } from '../../project-marketplaces.mjs';
import { currentSourceLocalPaths } from '../../routing-source-evidence.mjs';

export const root = path.resolve(import.meta.dirname, '../../..');
export const pkl = process.env.PKL_BIN;
export const native = { skip: !pkl };
/** @param {import("node:test").TestContext} t */
export function temporary(t) {
  const dir = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'slopsentral projection ')));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}
/** @param {string} directory */
export function tree(directory) {
  return new Map(fs.readdirSync(directory, { recursive: true, encoding: 'utf8' }).filter(f => fs.statSync(path.join(directory, f)).isFile())
    .sort().map(f => [f, { bytes: fs.readFileSync(path.join(directory, f)), mode: fs.statSync(path.join(directory, f)).mode & 0o777 }]));
}
/** The directory of the catalog and the lock in the tree of each host. */
export const catalogs = /** @type {const} */ ({ codex: '.agents/plugins', 'github-copilot': '.github/plugin',
  amp: '.amp/plugins', pi: '.pi/slopsentral', claude: '.claude-plugin' });
/** @typedef {keyof typeof catalogs} Harness */
/**
 * Project a harness, and return the output directory with the source identity in its lock.
 * @param {{ source: string, harness: Harness, out: string, env?: NodeJS.ProcessEnv }} options
 */
export function projectXchg({ source, harness, out, env = process.env }) {
  const result = spawnSync('python3', [path.join(root, 'tools/xchg_project.py'),
    '--source', source, '--harness', harness, '--out', out], { encoding: 'utf8', env });
  if (result.error) throw result.error;
  if (result.status !== 0) {
    const { message } = JSON.parse(result.stderr);
    throw Object.assign(new Error(message), { outcome: { code: message.split(': ', 1)[0] } });
  }
  const lock = JSON.parse(fs.readFileSync(path.join(out, catalogs[harness], 'xchg-lock.json'), 'utf8'));
  return { type: 'PROJECTED', sourceSha: lock.provenance.sourceDigest, out };
}
/**
 * The command that publishes a harness, as the owner lists state it.
 * @param {string} harness
 */
export function projectorOf(harness) {
  return execFileSync('python3', ['tools/xchg_project.py', '--projector-of', harness], { cwd: root, encoding: 'utf8' }).trim();
}
/**
 * Project the published Pi tree of this checkout, and return the package in it.
 * @param {string} out
 */
export function projectPi(out) {
  execFileSync('python3', [projectorOf('pi'), '--source', root, '--harness', 'pi', '--out', out], { cwd: root });
  return path.join(out, '.pi/slopsentral');
}
/**
 * The projections that the tests of the Pkl command compare: that command for Pi, and xchg otherwise.
 * xchg publishes Pi too; `projectPi` gives that tree. This function goes with the Pkl command.
 * @param {{ source: string, harness: Harness, out: string }} options
 */
export function projectPublished({ source, harness, out }) {
  return harness === 'pi' ? project({ source, harness, out }) : projectXchg({ source, harness, out });
}
/**
 * @param {import("node:test").TestContext} t
 * @param {string} behavior
 */
export function fake(t, behavior) {
  const dir = temporary(t);
  const executable = path.join(dir, 'fake-pkl');
  fs.writeFileSync(executable, `#!${process.execPath}\nif(process.argv.includes('--version')) { console.log('Pkl 0.32.0 (test boundary)'); process.exit(0); }\n${behavior}\n`, { mode: 0o755 });
  return { dir, executable };
}
/** @param {import("node:test").TestContext} t */
export function sourceFixture(t) {
  const dir = temporary(t);
  const repo = path.join(dir, 'repo');
  fs.mkdirSync(repo);
  fs.cpSync(path.join(root, 'source'), path.join(repo, 'source'), { recursive: true,
    filter: p => !p.split(path.sep).some(part => part === '__pycache__') });
  for (const relative of externalEvidencePaths(repo)) {
    const destination = path.join(repo, relative);
    fs.mkdirSync(path.dirname(destination), { recursive: true });
    fs.copyFileSync(path.join(root, relative), destination);
    fs.chmodSync(destination, fs.statSync(path.join(root, relative)).mode & 0o777);
  }
  execFileSync('git', ['init', '-q'], { cwd: repo });
  execFileSync('git', ['-c', 'user.name=Projection', '-c', 'user.email=projection@example.invalid', 'commit', '--allow-empty', '-qm', 'projection source'], { cwd: repo });
  return { dir, repo };
}
/** @param {string} repo */
export function externalEvidencePaths(repo) {
  const directory = path.join(repo, 'source/evals');
  const references = new Set();
  for (const relative of fs.readdirSync(directory, { recursive: true, encoding: 'utf8' }).filter(name => name.endsWith('.json'))) {
    const payload = JSON.parse(fs.readFileSync(path.join(directory, relative), 'utf8'));
    if (payload.type !== 'ROUTING_CASE_SET') continue;
    for (const entry of payload.cases)
      for (const ref of currentSourceLocalPaths(entry.source))
        if (!ref.startsWith('source/')) references.add(ref);
  }
  return [...references].sort();
}
/**
 * The check that `project` threw its typed rejection with one of these codes.
 * @param {string[]} codes
 */
export function rejectedWith(...codes) {
  /** @param {Error & { outcome?: { code: string } }} error */
  return error => {
    assert.ok(error.outcome && codes.includes(error.outcome.code), `${codes.join(' or ')} expected: ${error} ${JSON.stringify(error.outcome)}`);
    return true;
  };
}
