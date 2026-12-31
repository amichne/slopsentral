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
 * `UNMAPPED` names a policy key that `skill.json` has no field for.
 * @typedef {{ type: 'ALLOWS_IMPLICIT' } | { type: 'BLOCKS_IMPLICIT' }} HostPolicy
 * @typedef {HostPolicy | { type: 'UNREADABLE', text: string } | { type: 'UNMAPPED', key: string } | Extract<Frontmatter, { type: 'FRONTMATTER_UNREADABLE' }>} HostEncoding
 */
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
 * @param {string} source
 * @returns {{ type: 'PATTERN', pattern: RegExp } | { type: 'NOT_A_PATTERN' }}
 */
function compilePattern(source) {
  try {
    return { type: 'PATTERN', pattern: new RegExp(source, 'u') };
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error;
    return { type: 'NOT_A_PATTERN' };
  }
}

/**
 * @param {GovernedActionFact} fact
 * @param {number} index
 * @returns {SkillFactsIssue[]}
 */
function governedIssues({ pattern, example }, index) {
  const compiled = compilePattern(pattern);
  switch (compiled.type) {
    case 'NOT_A_PATTERN':
      return [{ field: `governs.${index}.pattern`, message: `\`${pattern}\` is not a regular expression` }];
    case 'PATTERN':
      return compiled.pattern.test(example) ? []
        : [{ field: `governs.${index}.example`, message: `\`${example}\` does not match \`${pattern}\`` }];
  }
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
  const issues = value.governs.flatMap(governedIssues);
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

/**
 * The frontmatter lines that name `key`, quoted or not.
 * @param {string} frontmatter
 * @param {'disable-model-invocation' | 'user-invocable'} key
 */
function linesNaming(frontmatter, key) {
  const named = new RegExp(`^\\s*["']?${key}["']?\\s*:`, 'u');
  return frontmatter.split('\n').filter(line => named.test(line));
}

/**
 * @param {string} text
 * @returns {HostEncoding}
 */
function readSkillPolicy(text) {
  const frontmatter = delimitFrontmatter(text);
  if (frontmatter.type === 'FRONTMATTER_UNREADABLE') return frontmatter;
  if (linesNaming(frontmatter.text, 'user-invocable').length > 0) return { type: 'UNMAPPED', key: 'user-invocable' };
  const lines = linesNaming(frontmatter.text, 'disable-model-invocation');
  const [line] = lines;
  if (line === undefined) return { type: 'ALLOWS_IMPLICIT' };
  const [, value] = line.match(/^disable-model-invocation: (true|false)$/u) ?? [];
  if (lines.length > 1 || value === undefined) return { type: 'UNREADABLE', text: lines.join('; ') };
  return { type: value === 'true' ? 'BLOCKS_IMPLICIT' : 'ALLOWS_IMPLICIT' };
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
    form: 'write `disable-model-invocation: true` or `false` once',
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
      case 'UNMAPPED':
        return [{ file, field: encoded.key, message: 'skill.json cannot declare this policy, because no host mapping exists for it yet; remove the key' }];
      case 'ALLOWS_IMPLICIT':
      case 'BLOCKS_IMPLICIT':
        return encoded.type === policy ? []
          : [{ file, field, message: `skill.json declares ${invocation}, which ${rule} \`${blocking}\`` }];
    }
  });
}
