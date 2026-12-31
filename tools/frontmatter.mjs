// The one reader of YAML frontmatter for the source validator and the catalogs. It has no dependency, so a projector can copy it.

/**
 * The text between the two fences of a Markdown file, or the reason that no exact reading finds it.
 * @typedef {{ type: 'FRONTMATTER', text: string } | { type: 'FRONTMATTER_UNREADABLE', reason: string }} Frontmatter
 */
/** @typedef {{ number: number, text: string, reason: string }} RejectedLine */

/**
 * Hosts disagree about where an inexact fence ends the frontmatter, so only an exact pair of fences delimits it.
 * @param {string} text
 * @returns {Frontmatter}
 */
export function delimitFrontmatter(text) {
  const lines = text.split('\n');
  const closing = lines.findIndex((line, index) => index > 0 && line.startsWith('---'));
  const region = closing < 0 ? lines : lines.slice(0, closing + 1);
  /** @type {(reason: string) => Frontmatter} */
  const unreadable = reason => ({ type: 'FRONTMATTER_UNREADABLE', reason });
  if (region.some(line => line.includes('\r'))) return unreadable('it contains a carriage return; use line feeds');
  if (lines[0] !== '---') return unreadable('the first line must be exactly `---`');
  if (closing < 0) return unreadable('no line closes it with `---`');
  if (lines[closing] !== '---') return unreadable('the closing line must be exactly `---`');
  return { type: 'FRONTMATTER', text: lines.slice(1, closing).join('\n') };
}

/** The one key whose value is a boolean. Its reader accepts only the exact words `true` and `false`. */
export const policyKey = 'disable-model-invocation';
/** Every key that the frontmatter of a SKILL.md can hold. A host can read a policy from any other key. */
export const skillFrontmatterKeys = new Set(['name', 'description', policyKey]);
const inQuotes = 'write the value in double quotes';

/**
 * Reads the text that YAML gives a one-line scalar. Each form that a YAML parser reads as something else is rejected.
 * @param {string} scalar
 * @returns {{ type: 'TEXT', text: string } | { type: 'NOT_TEXT', reason: string }}
 */
function readScalarText(scalar) {
  /** @type {(reason: string) => { type: 'NOT_TEXT', reason: string }} */
  const rejected = reason => ({ type: 'NOT_TEXT', reason });
  if (scalar.startsWith('"')) {
    const [, text] = scalar.match(/^"((?:[^"\\]|\\["\\])*)"$/u) ?? [];
    return text === undefined ? rejected('must close its double quote at the end of the line and escape only `\\"` and `\\\\`')
      : { type: 'TEXT', text: text.replace(/\\(.)/gu, '$1') };
  }
  if (scalar.startsWith("'")) {
    const [, text] = scalar.match(/^'((?:[^']|'')*)'$/u) ?? [];
    return text === undefined ? rejected("must close its single quote at the end of the line and write each inner one as `''`")
      : { type: 'TEXT', text: text.replaceAll("''", "'") };
  }
  if (/:(?: |$)/u.test(scalar)) return rejected(`has a colon that YAML reads as the end of a key; ${inQuotes}`);
  if (scalar.includes(' #')) return rejected(`has a \`#\` that YAML reads as the start of a comment; ${inQuotes}`);
  // YAML 1.1 also reads `yes`, `no`, `on`, `off`, `y`, and `n` as booleans.
  if (!/^[a-z](?:.*\S)?$/iu.test(scalar) || /^(?:true|false|null|yes|no|on|off|y|n)$/iu.test(scalar))
    return rejected(`is not text in every YAML parser; ${inQuotes}`);
  return { type: 'TEXT', text: scalar };
}

// The characters that YAML allows, without a tab, a byte order mark, and U+0085, U+2028, and U+2029, which end a line in YAML 1.1.
const yamlText = '[ -~\\u00a0-\\u2027\\u202a-\\ud7ff\\ue000-\\ufefe\\uff00-\\ufffd\\u{10000}-\\u{10ffff}]*';
const fieldLine = new RegExp(`^([a-z-]+):(?: (${yamlText}))?$`, 'u');
const commentLine = new RegExp(`^ *#${yamlText}$`, 'u');

/**
 * Reads frontmatter in which each line is a plain key from `keys`, used once, with a one-line value. Each value is the
 * text that a YAML parser reads, except that `disable-model-invocation` keeps its spelling. A YAML parser can read a key
 * from many other forms, so every other line is rejected. `number` counts from the opening fence.
 * @param {string} frontmatter
 * @param {ReadonlySet<string>} keys
 * @param {{ comments?: boolean }} [options] `comments` accepts lines that hold only a comment
 * @returns {{ fields: Map<string, string>, rejected: RejectedLine[] }}
 */
export function readFrontmatterFields(frontmatter, keys, { comments = false } = {}) {
  /** @type {Map<string, string>} */
  const fields = new Map();
  /** @type {RejectedLine[]} */
  const rejected = [];
  const accepted = [...keys].map(key => `\`${key}\``).join(', ');
  for (const [index, text] of frontmatter.split('\n').entries()) {
    if (/^ *$/u.test(text) || (comments && commentLine.test(text))) continue;
    /** @param {string} reason */
    const reject = reason => rejected.push({ number: index + 2, text, reason });
    const [, key, value = ''] = text.match(fieldLine) ?? [];
    if (key === undefined || !keys.has(key) || fields.has(key)) {
      reject(`must be one of the plain keys ${accepted}, used once, as \`key: value\``);
      continue;
    }
    const scalar = key === policyKey ? /** @type {const} */ ({ type: 'TEXT', text: value }) : readScalarText(value);
    switch (scalar.type) {
      case 'TEXT':
        fields.set(key, scalar.text);
        break;
      case 'NOT_TEXT':
        reject(scalar.reason);
    }
  }
  return { fields, rejected };
}
