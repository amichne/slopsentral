// What xchg writes into the SKILL.md of a skill that only the user may start, for each host but Codex.
import fs from 'node:fs';
import path from 'node:path';

const line = 'disable-model-invocation: true\n';

/**
 * Only the user may start the skill in `source`.
 * @param {string} source
 * @returns {boolean}
 */
export function explicitOnly(source) {
  return JSON.parse(fs.readFileSync(path.join(source, 'skill.json'), 'utf8')).invocation === 'EXPLICIT_ONLY';
}

/**
 * The bytes that a host other than Codex gets for one file of the skill in `source`.
 * @param {string} source
 * @param {string} file
 */
export function shipped(source, file) {
  const bytes = fs.readFileSync(path.join(source, file));
  if (file !== 'SKILL.md' || !explicitOnly(source)) return bytes;
  return Buffer.from(bytes.toString('utf8').replace('\n---\n', `\n${line}---\n`));
}
