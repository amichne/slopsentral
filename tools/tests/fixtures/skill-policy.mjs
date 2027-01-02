// xchg writes one line into the SKILL.md of a skill that only the user may start, for each host but Codex.
import path from 'node:path';

const line = '\ndisable-model-invocation: true\n---\n';

/** @param {string} text */
export const blocksModel = text => text.includes(line);

/**
 * The bytes that the author wrote, from the bytes of a projected file of a skill.
 * @param {string} file
 * @param {Buffer} bytes
 */
export function authored(file, bytes) {
  return path.basename(file) === 'SKILL.md' ? Buffer.from(bytes.toString('utf8').replace(line, '\n---\n')) : bytes;
}
