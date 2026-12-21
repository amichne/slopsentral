// Check one independent wave. This reads declarations and never runs a supplied command.
import { existsSync, readFileSync, realpathSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

function requireThat(ok, message) {
  if (!ok) throw new Error(message);
}

function text(value) {
  return typeof value === 'string' && value.trim().length > 0 && !/[\x00-\x1f\x7f]/.test(value);
}

function strings(values) {
  return Array.isArray(values) && values.every(text);
}

function list(values, empty = 'none') {
  return values.map(value => JSON.stringify(value)).join(', ') || empty;
}

function escapeBreaks(value) {
  return value.replace(/[\u0085\u2028\u2029]/g, char => '\\u' + char.charCodeAt(0).toString(16).padStart(4, '0'));
}

function checkPath(file) {
  requireThat(text(file) && !/[\\:*?\[\]]/.test(file) &&
    file.split('/').every(part => part && part !== '.' && part !== '..' && part.toLowerCase() !== '.git'),
  'Use a literal relative path without globs or traversal: ' + file);
}

function covers(root, file) {
  return root === file || file.startsWith(root + '/');
}

function assignments({ base, decision, reserved, reservedResources = [], tracks }) {
  requireThat(text(base) && text(decision) && strings(reserved) &&
    Array.isArray(tracks) && tracks.length, 'Need base, decision, reserved and tracks');
  requireThat(strings(reservedResources), 'Use a list of labels for reservedResources');
  const paths = new Map(), resources = new Set(reservedResources), byId = new Map();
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
    requireThat(['impact-scout', 'slice-owner', 'proof-reviewer'].includes(role) &&
      text(result) && text(target) && text(check) && strings(write) && strings(track.resources),
    'Incomplete brief ' + id);
    requireThat((role === 'slice-owner') === (write.length > 0), 'Invalid write grant ' + id);
    for (const file of write) grant(file, id);
    for (const resource of track.resources) {
      requireThat(!resources.has(resource), 'Shared exclusive resource ' + resource);
      resources.add(resource);
    }
    byId.set(id, track);
  }
  return byId;
}

function collect(tracks, reports) {
  const seen = new Map();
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
    seen.set(id, report);
  }
  return seen;
}

export function wave(plan, reports = []) {
  const tracks = assignments(plan);
  const seen = collect(tracks, reports);
  const open = [];
  const lines = ['Base ' + plan.base, plan.decision, 'Parent reserves ' + list(plan.reserved, 'no additional paths')];
  if (plan.reservedResources?.length) lines.push('Parent resources — ' + list(plan.reservedResources));
  for (const track of tracks.values()) {
    const report = seen.get(track.id);
    lines.push('', '## ' + JSON.stringify(track.id) + ' / ' + track.role, track.result, 'Target ' + track.target,
      'May write ' + list(track.write, 'nothing'),
      'Exclusive resources ' + list(track.resources), track.check);
    if (!report) {
      open.push(track.id);
      lines.push('OPEN — awaiting report');
      continue;
    }
    const mismatch = report.base !== plan.base || report.target !== track.target;
    if (mismatch || report.status !== 'passed') open.push(track.id);
    if (mismatch) lines.push('OPEN — base or target differs');
    lines.push(report.status + ' on ' + report.target + ' from ' + report.base, report.evidence,
      'Reported changes ' + list(report.changed));
  }
  lines.push('', 'Open tracks — ' + list(open));
  return { open: open.length > 0, text: escapeBreaks(lines.join('\n')) };
}

if (existsSync(process.argv[1]) && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const [, , file, ...reports] = process.argv;
    requireThat(file, 'Usage: node wave.mjs PLAN.json [REPORT.json ...]');
    const read = path => JSON.parse(readFileSync(path, 'utf8'));
    const result = wave(read(file), reports.map(read));
    console.log(result.text);
    if (reports.length && result.open) process.exitCode = 1;
  } catch (error) {
    console.error(escapeBreaks(error.message));
    process.exitCode = 2;
  }
}
