// The facts that each skill declares once in `skill.json`, from which xchg writes the form of each host.
import fs from 'node:fs';
import path from 'node:path';
import { Ajv2020 } from 'ajv/dist/2020.js';
import { delimitFrontmatter, readFrontmatterFields, skillFrontmatterKeys } from './frontmatter.mjs';
import { GovernedPattern, exampleTextProblem } from './governs-match.mjs';

/** @import { ErrorObject } from 'ajv' */
/** @import { GovernedActionFact, SkillFacts, SkillFactsIssue, SkillFactsResult, SkillInvocation } from './source-types.mts' */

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
 * @param {GovernedActionFact} fact
 * @param {number} index
 * @returns {SkillFactsIssue[]}
 */
function governedIssues({ pattern, example }, index) {
  const parsed = GovernedPattern.parse(pattern);
  switch (parsed.type) {
    case 'NOT_PORTABLE':
      return [{ field: `governs.${index}.pattern`, message: `\`${pattern}\` ${parsed.reason}` }];
    case 'PATTERN': {
      const problem = exampleTextProblem(example)
        ?? (parsed.pattern.search(example).found ? undefined : `does not match \`${pattern}\``);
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
 * What `invocation` says about the opening of a description.
 * @param {SkillInvocation} invocation
 * @returns {{ opens: boolean, rule: 'forbids' | 'requires' }}
 */
function openingRule(invocation) {
  switch (invocation) {
    case 'IMPLICIT':
      return { opens: false, rule: 'forbids' };
    case 'EXPLICIT_ONLY':
      return { opens: true, rule: 'requires' };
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
  const { opens, rule } = openingRule(invocation);
  return description.startsWith(explicitOpening) === opens ? []
    : [{ field: 'description', message: `skill.json declares ${invocation}, which ${rule} the opening \`${explicitOpening}\`` }];
}

// xchg writes the policy of each host from `invocation`, so a file or a key for one host would be a second copy.
/**
 * What the skill in `directory` states in the form of one host, and the frontmatter lines that a host could read so.
 * @param {string} directory
 * @returns {{ file: string, message: string }[]}
 */
export function hostFileIssues(directory) {
  const openai = readOptional(path.join(directory, 'agents/openai.yaml')) === undefined ? []
    : [{ file: 'agents/openai.yaml', message: 'xchg writes this file; state `invocation` in skill.json, and a `presentation` in the plugin of the skill' }];
  const frontmatter = delimitFrontmatter(readOptional(path.join(directory, 'SKILL.md')) ?? '');
  /** @param {string} message */
  const line = message => ({ file: 'SKILL.md', message: `frontmatter: ${message}` });
  switch (frontmatter.type) {
    case 'FRONTMATTER_UNREADABLE':
      return [line(`UNREADABLE: ${frontmatter.reason}`), ...openai];
    case 'FRONTMATTER':
      return [...readFrontmatterFields(frontmatter.text, skillFrontmatterKeys).rejected
        .map(({ number, text, reason }) => line(`line ${number}: \`${text}\` ${reason}`)), ...openai];
  }
}
