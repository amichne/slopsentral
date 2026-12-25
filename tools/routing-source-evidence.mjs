import fs from 'node:fs';
import path from 'node:path';

/** @import { CurrentSource } from './source-types.mts' */

const unsupportedControls = /[\p{Cc}\p{Zl}\p{Zp}]/u;

/**
 * @param {CurrentSource | undefined} source
 * @returns {string[]}
 */
export function currentSourceLocalPaths(source) {
  if (source?.type !== 'CURRENT_SOURCE' || !Array.isArray(source.evidenceRefs)) return [];
  // A path starts with a single filename segment or an absolute/drive prefix.
  // Keep URI references and descriptive sentences outside the file contract.
  return source.evidenceRefs.filter(ref => {
    if (typeof ref !== 'string') return false;
    if (unsupportedControls.test(ref)) return true;
    const candidate = ref.trim();
    return path.win32.parse(candidate).root !== ''
      || (!/^[A-Za-z][A-Za-z0-9+.-]*:/.test(candidate)
        && /^(?:[/\\]|[^\s/\\:]+(?:[/\\]|$))/.test(candidate));
  });
}

/**
 * Historical source kinds preserve their recorded paths at capture time.
 * @param {CurrentSource | undefined} source
 * @param {string} repoRoot
 * @param {string} owner
 */
export function currentSourceEvidenceFindings(source, repoRoot, owner) {
  if (source?.type !== 'CURRENT_SOURCE') return [];
  if (!Array.isArray(source.evidenceRefs) || source.evidenceRefs.length === 0) {
    return [`${owner}: CURRENT_SOURCE evidenceRefs must be non-empty`];
  }
  const findings = [];
  const root = fs.realpathSync(repoRoot);
  const localPaths = new Set(currentSourceLocalPaths(source));
  for (const ref of source.evidenceRefs) {
    if (typeof ref !== 'string') {
      findings.push(`${owner}: CURRENT_SOURCE evidenceRefs must contain non-empty strings`);
      continue;
    }
    if (unsupportedControls.test(ref)) {
      const shown = JSON.stringify(ref).replace(/[\p{Cc}\p{Zl}\p{Zp}]/gu,
        character => `\\u${character.charCodeAt(0).toString(16).padStart(4, '0')}`);
      findings.push(`${owner}: CURRENT_SOURCE evidence reference has unsupported control characters: ${shown}`);
      continue;
    }
    if (!ref.trim()) {
      findings.push(`${owner}: CURRENT_SOURCE evidenceRefs must contain non-empty strings`);
      continue;
    }
    if (!localPaths.has(ref)) continue;
    if (ref !== ref.trim() || path.win32.parse(ref).root !== '' || ref.includes('\\')
        || ref.split('/').some(segment => ['', '.', '..'].includes(segment))) {
      findings.push(`${owner}: CURRENT_SOURCE evidence path is invalid: ${ref}`);
      continue;
    }
    const candidate = path.resolve(root, ref);
    try {
      const real = fs.realpathSync(candidate);
      const relative = path.relative(root, real);
      if (relative === '..' || relative.startsWith('..' + path.sep)
          || path.isAbsolute(relative) || !fs.statSync(real).isFile()) {
        findings.push(`${owner}: CURRENT_SOURCE evidence path is invalid: ${ref}`);
      }
    } catch {
      findings.push(`${owner}: CURRENT_SOURCE evidence file is unavailable: ${ref}`);
    }
  }
  return findings;
}
