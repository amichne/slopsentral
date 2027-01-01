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
/**
 * The keys of an agent that hold one line of text. Every host gets each agent, so no key has a value that only one host
 * knows, such as the name of a model.
 */
const agentTextKeys = new Set(['name', 'description', 'delegation']);
/** Every key that the frontmatter of an agent can hold. `skills` names the skills that the agent preloads. */
export const agentFrontmatterKeys = new Set([...agentTextKeys, 'skills']);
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

const preloadForm = 'PRELOAD_FORM: write `skills:` once, then each skill on a line of its own, as `  - name`';
const preloadItem = /^  - ([a-z][a-z0-9]*(?:-[a-z0-9]+)*)$/u;
// A line that can belong to a preload list in another form.
const preloadLine = /^ *(?:-|["']?skills\b)/u;

/**
 * The skill that one line of a preload list names.
 * @param {string} line
 * @returns {string | undefined} `undefined` when the line is not an item of the list
 */
function preloadedSkill(line) {
  const [, name] = line.match(preloadItem) ?? [];
  return name !== undefined && readScalarText(name).type === 'TEXT' ? name : undefined;
}

/**
 * The one reader of an agent's frontmatter. `skills` holds the skills that the agent preloads, in the order of its
 * author, and is empty without the key. The list has one form, which is the form that xchg writes for a host.
 * `frontmatter` in `xchg_ir.py` reads the same form.
 * @param {string} frontmatter
 * @returns {{ fields: Map<string, string>, skills: string[], rejected: RejectedLine[] }}
 */
export function readAgentFrontmatter(frontmatter) {
  const lines = frontmatter.split('\n');
  const key = lines.indexOf('skills:');
  /** @type {string[]} */
  const skills = [];
  for (const line of key < 0 ? [] : lines.slice(key + 1)) {
    const skill = preloadedSkill(line);
    if (skill === undefined) break;
    skills.push(skill);
  }
  // A list takes its lines. An empty line in their place keeps the number of each later line.
  if (skills.length) lines.fill('', key, key + 1 + skills.length);
  const { fields, rejected } = readFrontmatterFields(lines.join('\n'), agentTextKeys, { comments: true });
  return { fields, skills, rejected: rejected.map(line => preloadLine.test(line.text) ? { ...line, reason: preloadForm } : line) };
}
