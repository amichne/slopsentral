// The facts that each skill declares once in `skill.json`, and the host files that must agree with them.
import fs from 'node:fs';
import path from 'node:path';
import { Ajv2020 } from 'ajv/dist/2020.js';

/** @import { ErrorObject } from 'ajv' */
/** @import { GovernedActionFact, SkillFacts, SkillFactsIssue, SkillFactsResult, SkillInvocation } from './source-types.mts' */

/**
 * The text between the two fences of a Markdown file, or the reason that no exact reading finds it.
 * @typedef {{ type: 'FRONTMATTER', text: string } | { type: 'FRONTMATTER_UNREADABLE', reason: string }} Frontmatter
 */
/**
 * What one host file says about implicit invocation. `UNREADABLE` holds the text that no exact reading covers.
 * `LINES_REJECTED` holds the frontmatter lines outside the closed set of keys.
 * @typedef {{ type: 'ALLOWS_IMPLICIT' } | { type: 'BLOCKS_IMPLICIT' }} HostPolicy
 * @typedef {HostPolicy | { type: 'UNREADABLE', text: string } | { type: 'LINES_REJECTED', lines: readonly RejectedLine[] } | Extract<Frontmatter, { type: 'FRONTMATTER_UNREADABLE' }>} HostEncoding
 */
/** @typedef {{ number: number, text: string }} RejectedLine */
/**
 * `blocking` is the text that stops implicit invocation; `form` tells an author what the reader accepts.
 * @typedef {{ file: string, field: string, blocking: string, form: string, read: (text: string) => HostEncoding }} HostFile
 */

const schema = JSON.parse(fs.readFileSync(new URL('../source/schemas/primitives/skill-facts.schema.json', import.meta.url), 'utf8'));
const validate = /** @type {import('ajv').ValidateFunction<SkillFacts>} */ (
  new Ajv2020({ strict: true, allErrors: true }).compile(schema));

/**
 * @param {string} file
 * @returns {string | undefined} `undefined` when the file is absent
 */
function readOptional(file) {
  try {
    return fs.readFileSync(file, 'utf8');
  } catch (error) {
    if (error instanceof Error && 'code' in error && error.code === 'ENOENT') return undefined;
    throw error;
  }
}

/**
 * @param {ErrorObject} error
 * @returns {SkillFactsIssue}
 */
function schemaIssue({ instancePath, keyword, params, message }) {
  const parents = instancePath.split('/').slice(1);
  /** @param {string[]} names */
  const field = (...names) => [...parents, ...names].join('.') || '(root)';
  if (keyword === 'required') return { field: field(params.missingProperty), message: 'is required' };
  if (keyword === 'additionalProperties') return { field: field(params.additionalProperty), message: 'is not a declared field' };
  if (keyword === 'enum') return { field: field(), message: `${message}: ${params.allowedValues.join(', ')}` };
  return { field: field(), message: message ?? `violates ${keyword}` };
}

/**
 * The portable subset of xchg at the commit that `tools/xchg.json` pins; `tools/governs_grammar.py` writes the file.
 * @type {{ portable: string, token: string, unbounded: string, variable: string, printable: string, limits: Record<string, number>, longest: number }}
 */
const grammar = JSON.parse(fs.readFileSync(new URL('governs-grammar.json', import.meta.url), 'utf8'));

/** @param {string} source */
const whole = source => new RegExp(`^(?:${source})$`, 'u');
const portable = whole(grammar.portable);
const printable = whole(grammar.printable);
const unbounded = whole(grammar.unbounded);
const variable = whole(grammar.variable);
const ignoresCase = '(?i)';

/**
 * Compiles a governed pattern as xchg reads it: JavaScript takes a leading `(?i)` as a flag. Throws a SyntaxError.
 * @param {string} source
 */
export function governedPattern(source) {
  const folded = source.startsWith(ignoresCase);
  return new RegExp(folded ? source.slice(ignoresCase.length) : source, folded ? 'iu' : 'u');
}

/**
 * How many of each limited construct a pattern of the portable subset has, under the names that xchg gives them.
 * @param {string} source
 * @returns {ReadonlyMap<string, number>}
 */
function constructCounts(source) {
  const tokens = [...source.matchAll(new RegExp(grammar.token, 'gu'))];
  const repeats = tokens.flatMap(token => [token[2], token[5]]).filter(repeat => repeat !== undefined);
  let outline = tokens.map(token => token[3] ? '(' : token[4] ? ')' : token[6] ? '|' : '').join('');
  const bars = outline.split('|').length - 1;
  for (let before = ''; before !== outline;) {
    before = outline;
    outline = outline.replace(/\([^()|]*\)/gu, '');
  }
  return new Map([
    ['unbounded repeats', repeats.filter(repeat => unbounded.test(repeat)).length],
    ['other variable quantifiers', repeats.filter(repeat => variable.test(repeat)).length],
    ['groups with alternatives', outline.split('(').length - 1],
    ['alternation bars', bars],
  ]);
}

/**
 * The text of a pattern from the first construct that no token of the grammar covers. A repeat that is not allowed
 * there, or the `?` of a special group, is shown with the token before it.
 * @param {string} source
 */
function unsupportedConstruct(source) {
  const start = source.startsWith(ignoresCase) ? ignoresCase.length : 0;
  let previous = start;
  let end = start;
  for (const [token] of source.slice(start).matchAll(new RegExp(grammar.token, 'guy'))) {
    previous = end;
    end += token.length;
  }
  return source.slice(/[*+?{]/u.test(source.charAt(end)) ? previous : end);
}

/**
 * @param {string} source
 * @returns {{ type: 'PATTERN', pattern: RegExp } | { type: 'NOT_PORTABLE', reason: string }}
 */
function parsePattern(source) {
  /** @type {(reason: string) => { type: 'NOT_PORTABLE', reason: string }} */
  const rejected = reason => ({ type: 'NOT_PORTABLE', reason });
  if (source.length > grammar.longest) return rejected(`is longer than ${grammar.longest} characters`);
  if (!portable.test(source)) return rejected(`leaves the portable subset of xchg at \`${unsupportedConstruct(source)}\``);
  const counts = constructCounts(source);
  for (const [construct, limit] of Object.entries(grammar.limits)) {
    const count = counts.get(construct);
    if (count === undefined) throw new Error(`tools/governs-grammar.json limits ${construct}, which the validator cannot count`);
    if (count > limit) return rejected(`has ${count} ${construct}; the portable subset of xchg allows ${limit}`);
  }
  try {
    return { type: 'PATTERN', pattern: governedPattern(source) };
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error;
    return rejected('is not a regular expression');
  }
}

/**
 * @param {string} example
 * @param {string} source
 * @param {RegExp} pattern the compiled `source`
 * @returns {string | undefined} why xchg refuses the example, or `undefined` when it does not
 */
function exampleProblem(example, source, pattern) {
  if (example.length > grammar.longest) return `is longer than ${grammar.longest} characters`;
  if (!printable.test(example)) return 'is not one line of printable ASCII';
  return pattern.test(example) ? undefined : `does not match \`${source}\``;
}

/**
 * @param {GovernedActionFact} fact
 * @param {number} index
 * @returns {SkillFactsIssue[]}
 */
function governedIssues({ pattern, example }, index) {
  const parsed = parsePattern(pattern);
  switch (parsed.type) {
    case 'NOT_PORTABLE':
      return [{ field: `governs.${index}.pattern`, message: `\`${pattern}\` ${parsed.reason}` }];
    case 'PATTERN': {
      const problem = exampleProblem(example, pattern, parsed.pattern);
      return problem === undefined ? [] : [{ field: `governs.${index}.example`, message: `\`${example}\` ${problem}` }];
    }
  }
}

/**
 * A discovery case selects an action by its example, so an example names one entry. The schema compares whole entries.
 * @param {readonly GovernedActionFact[]} governs
 * @returns {SkillFactsIssue[]}
 */
function repeatedExampleIssues(governs) {
  return governs.flatMap(({ example }, index) => {
    const first = governs.findIndex(entry => entry.example === example);
    return first === index ? []
      : [{ field: `governs.${index}.example`, message: `\`${example}\` repeats the example of governs.${first}; give each entry its own example` }];
  });
}

/**
 * Reads the declared facts of the skill in `directory`. An absent file is a result of its own, never a default.
 * @param {string} directory
 * @returns {SkillFactsResult}
 */
export function loadSkillFacts(directory) {
  const text = readOptional(path.join(directory, 'skill.json'));
  if (text === undefined) return { type: 'SKILL_FACTS_MISSING' };
  /** @type {unknown} */
  let value;
  try {
    value = JSON.parse(text);
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error;
    return { type: 'SKILL_FACTS_NOT_JSON' };
  }
  if (!validate(value)) return { type: 'SKILL_FACTS_REJECTED', issues: (validate.errors ?? []).map(schemaIssue) };
  const issues = [...value.governs.flatMap(governedIssues), ...repeatedExampleIssues(value.governs)];
  if (issues.length > 0) return { type: 'SKILL_FACTS_REJECTED', issues };
  return { type: 'SKILL_FACTS_LOADED', facts: value };
}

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

/** Every key that the frontmatter of a SKILL.md can hold. A host can read a policy from any other key. */
export const skillFrontmatterKeys = new Set(['name', 'description', 'disable-model-invocation']);

/**
 * Reads frontmatter in which each line is a plain key from `keys`, used once, with a value or nothing. A YAML parser
 * can read a key from many other forms, so every other line is rejected. `number` counts from the opening fence.
 * @param {string} frontmatter
 * @param {ReadonlySet<string>} keys
 * @returns {{ fields: Map<string, string>, rejected: RejectedLine[] }}
 */
export function readFrontmatterFields(frontmatter, keys) {
  /** @type {Map<string, string>} */
  const fields = new Map();
  /** @type {RejectedLine[]} */
  const rejected = [];
  for (const [index, text] of frontmatter.split('\n').entries()) {
    if (!text.trim()) continue;
    // YAML 1.1 also ends a line at U+0085, U+2028, and U+2029, so a value holds none of them.
    const [, key, value = ''] = text.match(/^([a-z-]+):(?: ([^\u0085\u2028\u2029]*))?$/u) ?? [];
    if (key === undefined || !keys.has(key) || fields.has(key)) rejected.push({ number: index + 2, text });
    else fields.set(key, value);
  }
  return { fields, rejected };
}

/**
 * @param {string} text
 * @returns {HostEncoding}
 */
function readSkillPolicy(text) {
  const frontmatter = delimitFrontmatter(text);
  if (frontmatter.type === 'FRONTMATTER_UNREADABLE') return frontmatter;
  const { fields, rejected } = readFrontmatterFields(frontmatter.text, skillFrontmatterKeys);
  if (rejected.length > 0) return { type: 'LINES_REJECTED', lines: rejected };
  const value = fields.get('disable-model-invocation');
  switch (value) {
    case undefined:
    case 'false':
      return { type: 'ALLOWS_IMPLICIT' };
    case 'true':
      return { type: 'BLOCKS_IMPLICIT' };
    default:
      return { type: 'UNREADABLE', text: `disable-model-invocation: ${value}` };
  }
}

// The validator runs without a YAML parser, so any `policy` that is not in the exact form is unreadable.
/**
 * @param {string} text
 * @returns {HostEncoding}
 */
function readOpenAiPolicy(text) {
  /** @type {Set<string>} */
  const sections = new Set();
  let section = '';
  /** @type {string[]} */
  const values = [];
  for (const line of text.split('\n')) {
    if (/^\s*(?:#.*)?$/u.test(line)) continue;
    if (/^\S/u.test(line)) {
      const [, name] = line.match(/^([a-z_]+):$/u) ?? [];
      if (name === undefined || sections.has(name)) return { type: 'UNREADABLE', text: line };
      sections.add(name);
      section = name;
    } else if (section === 'policy') {
      const [, value] = line.match(/^ {2}allow_implicit_invocation: (true|false)$/u) ?? [];
      if (value === undefined || values.length > 0) return { type: 'UNREADABLE', text: line.trim() };
      values.push(value);
    }
  }
  return { type: values[0] === 'false' ? 'BLOCKS_IMPLICIT' : 'ALLOWS_IMPLICIT' };
}

/** @type {readonly HostFile[]} */
const hostFiles = [
  {
    file: 'SKILL.md',
    field: 'disable-model-invocation',
    blocking: 'disable-model-invocation: true',
    form: 'write `disable-model-invocation: true` or `false`',
    read: readSkillPolicy,
  },
  {
    file: 'agents/openai.yaml',
    field: 'policy.allow_implicit_invocation',
    blocking: 'allow_implicit_invocation: false',
    form: 'write a block `policy:` with `allow_implicit_invocation: true` or `false`',
    read: readOpenAiPolicy,
  },
];

/**
 * @param {SkillInvocation} invocation
 * @returns {{ policy: HostPolicy['type'], rule: 'forbids' | 'requires' }}
 */
function hostRule(invocation) {
  switch (invocation) {
    case 'IMPLICIT':
      return { policy: 'ALLOWS_IMPLICIT', rule: 'forbids' };
    case 'EXPLICIT_ONLY':
      return { policy: 'BLOCKS_IMPLICIT', rule: 'requires' };
  }
}

const acceptedKeys = [...skillFrontmatterKeys].map(key => `\`${key}\``).join(', ');
const explicitOpening = 'Explicit-only:';

/**
 * The opening of a description tells a reader the same policy that `skill.json` declares.
 * @param {string} description
 * @param {SkillInvocation} invocation
 * @returns {SkillFactsIssue[]}
 */
export function descriptionIssues(description, invocation) {
  const { policy, rule } = hostRule(invocation);
  /** @type {HostPolicy['type']} */
  const stated = description.startsWith(explicitOpening) ? 'BLOCKS_IMPLICIT' : 'ALLOWS_IMPLICIT';
  return stated === policy ? []
    : [{ field: 'description', message: `skill.json declares ${invocation}, which ${rule} the opening \`${explicitOpening}\`` }];
}

/**
 * Compares the host files of the skill in `directory` with its declared invocation. Without `agents/openai.yaml` a host
 * allows implicit invocation; without `SKILL.md` there is no frontmatter to read.
 * @param {string} directory
 * @param {SkillInvocation} invocation
 * @returns {(SkillFactsIssue & { file: string })[]}
 */
export function hostInvocationIssues(directory, invocation) {
  const { policy, rule } = hostRule(invocation);
  return hostFiles.flatMap(({ file, field, blocking, form, read }) => {
    const encoded = read(readOptional(path.join(directory, file)) ?? '');
    switch (encoded.type) {
      case 'FRONTMATTER_UNREADABLE':
        return [{ file, field: 'frontmatter', message: `UNREADABLE: ${encoded.reason}` }];
      case 'UNREADABLE':
        return [{ file, field, message: `cannot read \`${encoded.text}\`; ${form}` }];
      case 'LINES_REJECTED':
        return encoded.lines.map(({ number, text }) => ({ file, field: 'frontmatter',
          message: `line ${number}: \`${text}\` must be one of the plain keys ${acceptedKeys}, used once, as \`key: value\`` }));
      case 'ALLOWS_IMPLICIT':
      case 'BLOCKS_IMPLICIT':
        return encoded.type === policy ? []
          : [{ file, field, message: `skill.json declares ${invocation}, which ${rule} \`${blocking}\`` }];
    }
  });
}
