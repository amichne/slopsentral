// Load a plugin's instruction context for in-process hosts (Pi, Amp). It lives beside
// the Pi runtime so the adapter's relative import holds in source and in each bundle,
// where it ships as hooks/instruction-context.mjs.
//
// The rules match hooks/inject-instruction-context.py, which command-hook hosts
// (Claude Code, Codex) run at SessionStart; a conformance test holds the two to
// byte-identical context:
// - each bundled file stays inside the plugin, holds at most 32 KiB of UTF-8,
//   and is not empty after the removal that the comment on EDGE_CHARACTERS states;
//   together they hold at most 10,000 bytes of UTF-8, the one limit that fits every
//   host (see the comment in the Python script);
// - when instructions/context.json sets "userInstructions": true, the user's private
//   file follows under "## User instructions": $SLOPSENTRAL_USER_INSTRUCTIONS, else
//   $XDG_CONFIG_HOME/slopsentral/instructions.md, else ~/.config/slopsentral/instructions.md.
//   A missing file adds nothing; an unusable one, or one that would take the context
//   past 10,000 bytes, is skipped whole with a warning.
// A bundled failure throws, so the host refuses to load partial policy.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const MAX_CONTEXT_BYTES = 10_000;
export const MAX_POLICY_BYTES = 32 * 1024;
export const MAX_USER_BYTES = 8 * 1024;
export const USER_HEADING = '## User instructions';
// What a loader removes from the text of a policy file or of the user file, in this order:
// 1. One U+FEFF, the byte order mark, when the file starts with it.
// 2. Every character of EDGE_CHARACTERS at the start and at the end.
// Every other character stays, such as a second U+FEFF and U+001C to U+001F.
// EDGE_CHARACTERS lists the characters with the Unicode property White_Space.
// inject-instruction-context.py and instruction-context.mjs state this rule in the same words,
// because the trim functions of their languages remove different characters.
const BYTE_ORDER_MARK = '\ufeff';
const EDGE_CHARACTERS = '\u0009\u000a\u000b\u000c\u000d\u0020\u0085\u00a0\u1680'
  + '\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a'
  + '\u2028\u2029\u202f\u205f\u3000';
export const CONTEXT_FILE = 'instructions/context.json';

export class InstructionContextError extends Error {
  /** @param {string} code */
  constructor(code) {
    super(`Instruction context unavailable: ${code}`);
    this.code = code;
  }
}

/**
 * The size that MAX_CONTEXT_BYTES limits: the length in UTF-8 bytes.
 * @param {string} text
 */
const contextBytes = (text) => Buffer.byteLength(text, 'utf8');

/**
 * The text that a file delivers. Throws a TypeError when `raw` is not UTF-8.
 * `ignoreBOM` keeps the mark in the decoded text, so this function alone removes it.
 * @param {Uint8Array} raw
 */
export function fileText(raw) {
  const text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(raw);
  let start = text.startsWith(BYTE_ORDER_MARK) ? BYTE_ORDER_MARK.length : 0;
  let end = text.length;
  while (start < end && EDGE_CHARACTERS.includes(text.charAt(start))) start += 1;
  while (end > start && EDGE_CHARACTERS.includes(text.charAt(end - 1))) end -= 1;
  return text.slice(start, end);
}

/** @param {string | URL} base */
const rootOf = (base) => path.resolve(base instanceof URL ? fileURLToPath(base) : String(base));

/**
 * @param {string} root
 * @param {string} relativePath
 */
function readBundled(root, relativePath) {
  const file = path.resolve(root, relativePath);
  let real;
  try {
    real = fs.realpathSync(file);
  } catch {
    throw new InstructionContextError('POLICY_UNAVAILABLE');
  }
  if (path.relative(fs.realpathSync(root), real).startsWith('..')) throw new InstructionContextError('POLICY_ESCAPES_ROOT');
  const raw = fs.readFileSync(real);
  if (raw.length > MAX_POLICY_BYTES) throw new InstructionContextError('CONTEXT_TOO_LARGE');
  let text;
  try {
    text = fileText(raw);
  } catch {
    throw new InstructionContextError('INVALID_POLICY');
  }
  if (!text) throw new InstructionContextError('INVALID_POLICY');
  return text;
}

/** @returns {string | null} */
export function userInstructionsPath(env = process.env) {
  const explicit = env.SLOPSENTRAL_USER_INSTRUCTIONS;
  if (explicit) return path.isAbsolute(explicit) ? explicit : null;
  const config = env.XDG_CONFIG_HOME || (env.HOME ? path.join(env.HOME, '.config') : null);
  if (!config || !path.isAbsolute(config)) return null;
  return path.join(config, 'slopsentral', 'instructions.md');
}

/** @param {string} root */
function wantsUserInstructions(root) {
  const file = path.join(root, CONTEXT_FILE);
  if (!fs.existsSync(file)) return false;
  try {
    return JSON.parse(fs.readFileSync(file, 'utf8')).userInstructions === true;
  } catch {
    throw new InstructionContextError('INVALID_POLICY');
  }
}

/**
 * The warning is null or the message the Python injector reports as its systemMessage.
 * @param {string | null} file
 * @returns {{ text: string, warning: string | null }}
 */
export function readUserInstructions(file) {
  if (file === null || !fs.existsSync(file)) return { text: '', warning: null };
  let reason = null;
  let text = '';
  try {
    const raw = fs.readFileSync(file);
    if (raw.length > MAX_USER_BYTES) reason = `larger than ${MAX_USER_BYTES} bytes`;
    else text = fileText(raw);
  } catch (error) {
    reason = error instanceof TypeError ? 'not UTF-8 text' : 'unreadable';
  }
  if (reason !== null) return { text: '', warning: `User instructions at ${file} were not delivered: ${reason}` };
  return { text, warning: null };
}

/**
 * The context blocks, in order; joining them with a blank line gives the injector's text.
 * @param {string | URL} base
 * @param {readonly string[]} paths
 * @returns {{ blocks: string[], warning: string | null }}
 */
export function loadInstructionContext(base, paths, env = process.env) {
  const root = rootOf(base);
  const blocks = paths.map((p) => readBundled(root, p));
  const policy = blocks.join('\n\n');
  if (contextBytes(policy) > MAX_CONTEXT_BYTES) throw new InstructionContextError('CONTEXT_TOO_LARGE');
  if (!wantsUserInstructions(root)) return { blocks, warning: null };
  const file = userInstructionsPath(env);
  const user = readUserInstructions(file);
  if (!user.text) return { blocks, warning: user.warning };
  const block = `${USER_HEADING}\n\n${user.text}`;
  const size = contextBytes(`${policy}\n\n${block}`);
  if (size > MAX_CONTEXT_BYTES) {
    const reason = `CONTEXT_OVER_LIMIT, ${size} bytes with the bundled policy; the limit is ${MAX_CONTEXT_BYTES} bytes`;
    return { blocks, warning: `User instructions at ${file} were not delivered: ${reason}` };
  }
  return { blocks: [...blocks, block], warning: null };
}

/**
 * Amp entrypoint form: the blocks, with any warning reported on stderr.
 * @param {string | URL} base
 * @param {readonly string[]} paths
 */
export function loadInstructions(base, paths) {
  const { blocks, warning } = loadInstructionContext(base, paths);
  if (warning) console.error(warning);
  return blocks;
}
