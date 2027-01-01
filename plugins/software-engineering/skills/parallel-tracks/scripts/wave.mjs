// Check one independent wave. This reads declarations and, for a track with a worktree, the changed
// paths in Git. It never runs a supplied command and never writes to a repository.
import { spawnSync } from 'node:child_process';
import { existsSync, lstatSync, readFileSync, readdirSync, realpathSync } from 'node:fs';
import { isAbsolute, join } from 'node:path';
import { fileURLToPath } from 'node:url';

// `assignments` and `collect` test each field of these shapes, because both come from raw JSON.
/**
 * @typedef {object} Track
 * @property {string} id
 * @property {string} role
 * @property {string} result
 * @property {string} target
 * @property {string} check
 * @property {string[]} write
 * @property {string[]} resources
 * @property {string} [worktree]
 */
/**
 * @typedef {{ base: string, decision: string, reserved: string[], reservedResources?: string[], tracks: Track[] }} Plan
 */
/**
 * @typedef {{ id: string, changed: string[], evidence: string, target: string, base: string, status: string }} Report
 */

/**
 * @param {unknown} ok
 * @param {string} message
 * @returns {asserts ok}
 */
function requireThat(ok, message) {
  if (!ok) throw new Error(message);
}

/**
 * @param {unknown} value
 * @returns {value is string}
 */
function text(value) {
  return typeof value === 'string' && value.trim().length > 0 && !/[\x00-\x1f\x7f]/.test(value);
}

/**
 * @param {unknown} values
 * @returns {values is string[]}
 */
function strings(values) {
  return Array.isArray(values) && values.every(text);
}

/**
 * @param {readonly string[]} values
 * @param {string} [empty]
 */
function list(values, empty = 'none') {
  return values.map(value => JSON.stringify(value)).join(', ') || empty;
}

/** @param {string} value */
function escapeBreaks(value) {
  return value.replace(/[\u0085\u2028\u2029]/g, char => '\\u' + char.charCodeAt(0).toString(16).padStart(4, '0'));
}

/** @param {string} file */
function checkPath(file) {
  requireThat(text(file) && !/[\\:*?\[\]]/.test(file) &&
    file.split('/').every(part => part && part !== '.' && part !== '..' && part.toLowerCase() !== '.git'),
  'Use a literal relative path without globs or traversal: ' + file);
}

/**
 * @param {string} root
 * @param {string} file
 */
function covers(root, file) {
  return root === file || file.startsWith(root + '/');
}

// These variables point Git at another repository or index, for example inside a hook.
const locationVariables = ['GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_COMMON_DIR', 'GIT_DIR', 'GIT_INDEX_FILE',
  'GIT_NAMESPACE', 'GIT_OBJECT_DIRECTORY', 'GIT_PREFIX', 'GIT_WORK_TREE'];

/**
 * @param {string} cwd
 * @param {string[]} args
 * @param {(number | null)[]} [accept]
 */
function git(cwd, args, accept = [0]) {
  /** @type {NodeJS.ProcessEnv} */
  const env = { ...process.env, GIT_OPTIONAL_LOCKS: '0', GIT_NO_REPLACE_OBJECTS: '1', LC_ALL: 'C' };
  for (const name of locationVariables) delete env[name];
  const { error, status, stdout, stderr } = spawnSync('git', ['-c', 'core.fsmonitor=false', ...args],
    { cwd, env, maxBuffer: 2 ** 30 });
  requireThat(!error, 'Cannot run git in ' + cwd + ': ' + error?.message);
  // Git exits 0 after it skips a directory that it cannot read.
  requireThat(accept.includes(status) && !stderr.includes('could not open directory'),
    'git ' + args[0] + ' failed in ' + cwd + ': ' + stderr.toString().trim());
  try {
    return { status, output: new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(stdout) };
  } catch {
    throw new Error('A path in ' + cwd + ' is not UTF-8');
  }
}

/** @param {string} file */
function onDisk(file) {
  return lstatSync(file, { throwIfNoEntry: false }) !== undefined;
}

// Return each path whose changes `git status` cannot show, also inside submodules.
/**
 * @param {string} directory
 * @returns {string[]}
 */
function concealed(directory) {
  /** @param {string[]} args */
  const lines = (...args) => git(directory, ['ls-files', ...args, '-z']).output.split('\0').filter(Boolean);
  // Lowercase means assume-unchanged. S means skip-worktree, which a sparse checkout sets on absent files.
  const flagged = lines('-v').filter(line => /^[a-z]/.test(line) ||
    (line.startsWith('S') && onDisk(join(directory, line.slice(2))))).map(line => line.slice(2));
  const links = new Set(lines('-s').filter(line => line.startsWith('160000 ')).map(line => line.slice(line.indexOf('\t') + 1)));
  const nested = [...links].flatMap(name => {
    const file = join(directory, name);
    if (!lstatSync(file, { throwIfNoEntry: false })?.isDirectory()) return [];
    if (onDisk(join(file, '.git'))) return concealed(file).map(path => name + '/' + path);
    // Without a repository, Git reports nothing about the files in this directory.
    return readdirSync(file).length ? [name] : [];
  });
  return [...flagged, ...nested];
}

// Return each path that differs from the base in a commit, the index or the worktree, or null when
// HEAD does not descend from the base.
/**
 * @param {string} worktree
 * @param {string} base
 */
function observe(worktree, base) {
  /** @param {string[]} args */
  const read = (...args) => git(worktree, args).output;
  /** @param {string[]} args */
  const paths = (...args) => read(...args).split('\0').filter(Boolean);
  requireThat(existsSync(worktree), 'Missing worktree ' + worktree);
  requireThat(realpathSync(read('rev-parse', '--show-toplevel').replace(/\n$/, '')) === realpathSync(worktree),
    'Not the top of a worktree: ' + worktree);
  requireThat(git(worktree, ['rev-parse', '--verify', '--quiet', 'HEAD^{commit}'], [0, 1]).status === 0,
    'Unborn HEAD in ' + worktree);
  // A symbolic base such as HEAD would move with the worker and hide its commits.
  const commit = /^[0-9a-f]{7,64}$/.test(base) &&
    git(worktree, ['rev-parse', '--verify', '--quiet', base + '^{commit}'], [0, 1, 128]).output.trim();
  requireThat(commit && commit.startsWith(base), 'Base is not a commit ID in ' + worktree + ': ' + base);
  const hidden = concealed(worktree);
  requireThat(!hidden.length, 'Index flags or a missing submodule repository hide paths from Git in ' + worktree + ': ' + list(hidden));
  if (git(worktree, ['merge-base', '--is-ancestor', commit, 'HEAD'], [0, 1]).status) return null;
  // Without rename detection, Git lists the old and the new path. Do not use `git diff` here: it
  // refreshes the index file even without optional locks.
  const committed = paths('diff-tree', '-r', '-z', '--name-only', '--no-renames', '--ignore-submodules=none', commit, 'HEAD');
  const uncommitted = paths('status', '--porcelain', '-z', '--no-renames', '--untracked-files=all', '--ignore-submodules=none')
    // Drop the two status letters. A nested repository ends with a slash.
    .map(line => line.slice(3).replace(/\/$/, ''));
  return [...new Set([...committed, ...uncommitted])].sort();
}

/** @param {Plan} plan */
function assignments({ base, decision, reserved, reservedResources = [], tracks }) {
  requireThat(text(base) && text(decision) && strings(reserved) &&
    Array.isArray(tracks) && tracks.length, 'Need base, decision, reserved and tracks');
  requireThat(strings(reservedResources), 'Use a list of labels for reservedResources');
  /** @type {Map<string, string>} */
  const paths = new Map();
  /** @type {Set<string>} */
  const resources = new Set(reservedResources);
  /** @type {Map<string, Track>} */
  const byId = new Map();
  /** @type {Set<string>} */
  const worktrees = new Set();
  /**
   * @param {string} file
   * @param {string} id
   */
  function grant(file, id) {
    checkPath(file);
    // Fold final sigma and other case variants for collisions only. Grants stay literal.
    const key = file.normalize('NFD').toLowerCase().toUpperCase().normalize('NFC');
    for (const [path, owner] of paths) {
      requireThat(!covers(path, key) && !covers(key, path), 'Overlap ' + file + ' between ' + owner + ' and ' + id);
    }
    paths.set(key, id);
  }
  for (const file of reserved) grant(file, 'parent');
  for (const track of tracks) {
    const { id, role, result, target, check, write } = track;
    requireThat(text(id) && id !== 'parent' && !byId.has(id), 'Invalid or duplicate track ' + id);
    requireThat(['impact-scout', 'slice-owner', 'proof-reviewer', 'delivery-steward'].includes(role) &&
      text(result) && text(target) && text(check) && strings(write) && strings(track.resources),
    'Incomplete brief ' + id);
    requireThat((role === 'slice-owner') === (write.length > 0), 'Invalid write grant ' + id);
    if (track.worktree !== undefined) {
      const { worktree } = track;
      requireThat(text(worktree) && isAbsolute(worktree), 'Use an absolute worktree path for ' + id);
      const key = existsSync(worktree) ? realpathSync(worktree) : worktree;
      // Git cannot tell which of two tracks made a change.
      requireThat(!worktrees.has(key), 'Shared worktree ' + worktree);
      worktrees.add(key);
    }
    for (const file of write) grant(file, id);
    for (const resource of track.resources) {
      requireThat(!resources.has(resource), 'Shared exclusive resource ' + resource);
      resources.add(resource);
    }
    byId.set(id, track);
  }
  return byId;
}

/**
 * @param {ReadonlyMap<string, Track>} tracks
 * @param {readonly Report[]} reports
 * @param {string} planBase
 */
function collect(tracks, reports, planBase) {
  /** @type {Map<string, Report & { observed: string[] | null | undefined }>} */
  const seen = new Map();
  /** @type {string[]} */
  const outside = [];
  for (const report of reports) {
    const { id, changed, evidence, target, base, status } = report;
    const track = tracks.get(id);
    requireThat(track && !seen.has(id), 'Unknown or duplicate report ' + id);
    requireThat(strings(changed) && text(evidence) && text(target) && text(base) &&
      ['passed', 'failed', 'skipped', 'not run', 'blocked'].includes(status), 'Incomplete report ' + id);
    for (const file of changed) {
      checkPath(file);
      requireThat(track.write.some(path => covers(path, file)), 'Outside grant ' + id + ' ' + file);
    }
    const observed = track.worktree === undefined ? undefined : observe(track.worktree, planBase);
    for (const file of observed ?? []) {
      if (!track.write.some(path => covers(path, file))) {
        outside.push(id + ' ' + JSON.stringify(file) + (changed.includes(file) ? '' : ' (undeclared)'));
      }
    }
    seen.set(id, { ...report, observed });
  }
  requireThat(!outside.length, 'Outside grant in Git: ' + outside.join(', '));
  return seen;
}

/**
 * @param {Plan} plan
 * @param {readonly Report[]} [reports]
 */
export function wave(plan, reports = []) {
  const tracks = assignments(plan);
  const seen = collect(tracks, reports, plan.base);
  /** @type {string[]} */
  const open = [];
  const lines = ['Base ' + plan.base, plan.decision, 'Parent reserves ' + list(plan.reserved, 'no additional paths')];
  if (plan.reservedResources?.length) lines.push('Parent resources — ' + list(plan.reservedResources));
  for (const track of tracks.values()) {
    const report = seen.get(track.id);
    lines.push('', '## ' + JSON.stringify(track.id) + ' / ' + track.role, track.result, 'Target ' + track.target,
      'May write ' + list(track.write, 'nothing'),
      'Exclusive resources ' + list(track.resources), track.check);
    if (track.worktree !== undefined) lines.push('Worktree ' + JSON.stringify(track.worktree));
    if (!report) {
      open.push(track.id);
      lines.push('OPEN — awaiting report');
      continue;
    }
    const { changed, observed } = report;
    const mismatch = report.base !== plan.base || report.target !== track.target;
    const undeclared = observed?.filter(file => !changed.includes(file)) ?? [];
    const unseen = observed ? changed.filter(file => !observed.includes(file)) : [];
    const contradicted = observed === null || undeclared.length > 0 || unseen.length > 0;
    if (mismatch || contradicted || report.status !== 'passed') open.push(track.id);
    if (mismatch) lines.push('OPEN — base or target differs');
    lines.push(report.status + ' on ' + report.target + ' from ' + report.base, report.evidence,
      'Reported changes ' + list(changed));
    if (observed === undefined) lines.push('Change list declared by the worker, not observed in Git');
    else if (observed === null) lines.push('OPEN — worktree HEAD does not descend from the base, changes not compared');
    else lines.push('Observed changes in Git ' + list(observed));
    if (undeclared.length) lines.push('OPEN — undeclared changes ' + list(undeclared));
    if (unseen.length) lines.push('OPEN — declared changes that Git does not show ' + list(unseen));
  }
  lines.push('', 'Open tracks — ' + list(open));
  return { open: open.length > 0, text: escapeBreaks(lines.join('\n')) };
}

if (process.argv[1] && existsSync(process.argv[1]) && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const [, , file, ...reports] = process.argv;
    requireThat(file, 'Usage: node wave.mjs PLAN.json [REPORT.json ...]');
    /** @param {string} path */
    const read = path => JSON.parse(readFileSync(path, 'utf8'));
    const result = wave(read(file), reports.map(report => read(report)));
    console.log(result.text);
    if (reports.length && result.open) process.exitCode = 1;
  } catch (error) {
    console.error(escapeBreaks(error instanceof Error ? error.message : String(error)));
    process.exitCode = 2;
  }
}
