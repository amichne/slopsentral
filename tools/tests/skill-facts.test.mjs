import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { firstGoverned } from '../promptfoo/grade-discovery.mts';
import { skillFrontmatterKeys } from '../frontmatter.mjs';
import { hostInvocationIssues, loadSkillFacts } from '../skill-facts.mjs';

/** @import { GovernedActionFact, SkillInvocation } from '../source-types.mts' */
const root = path.resolve(import.meta.dirname, '../..');

/**
 * Edits one text file below a skill directory.
 * @typedef {(relative: string, transform: (text: string) => string) => void} Edit
 */

/**
 * Runs the validator on a copy of the source that `mutate` changed.
 * @param {import("node:test").TestContext} t
 * @param {(edit: Edit, skills: string) => void} mutate
 */
function validate(t, mutate) {
  const fixture = fs.mkdtempSync(path.join(os.tmpdir(), 'skill-facts-'));
  t.after(() => fs.rmSync(fixture, { recursive: true, force: true }));
  for (const entry of ['source', 'tools', 'docs', '.github'])
    fs.cpSync(path.join(root, entry), path.join(fixture, entry), { recursive: true,
      filter: file => !file.split(path.sep).includes('node_modules') });
  const skills = path.join(fixture, 'source/skills');
  mutate((relative, transform) => {
    const file = path.join(skills, relative);
    const before = fs.readFileSync(file, 'utf8');
    const after = transform(before);
    assert.notEqual(after, before, `${relative} must change`);
    fs.writeFileSync(file, after);
  }, skills);
  const result = spawnSync(process.execPath, [path.join(root, 'tools/validate-source-graph.mjs'), '--repo', fixture],
    { encoding: 'utf8', timeout: 60_000 });
  return { status: result.status, output: result.stdout + result.stderr, findings: result.stderr.split('\n').filter(Boolean) };
}

/**
 * Asserts the complete findings. No expected finding means that the validator passes.
 * @param {import("node:test").TestContext} t
 * @param {(edit: Edit, skills: string) => void} mutate
 * @param {string[]} expected
 */
function validates(t, mutate, expected) {
  const { status, output, findings } = validate(t, mutate);
  assert.equal(status, expected.length ? 1 : 0, output);
  assert.deepEqual(findings, expected.map(finding => `ERROR ${finding}`));
}

/** @param {string} text */
const withoutFrontmatterKey = text => text.replace('disable-model-invocation: true\n', '');
/** @param {string} text */
const explicitOnly = text => text.replace('"IMPLICIT"', '"EXPLICIT_ONLY"');
/** @param {string} text */
const implicit = text => text.replace('"EXPLICIT_ONLY"', '"IMPLICIT"');

test('the authored skills agree with their host encodings', t => {
  validates(t, () => {}, []);
});

test('rejects an explicit-only skill without the frontmatter key', t => {
  validates(t, edit => edit('kotlin-gradle-validation/SKILL.md', withoutFrontmatterKey), [
    'source/skills/kotlin-gradle-validation/SKILL.md: disable-model-invocation: skill.json declares EXPLICIT_ONLY, which requires `disable-model-invocation: true`',
  ]);
});

test('rejects an explicit-only skill without the openai.yaml policy', t => {
  validates(t, (edit, skills) => {
    fs.rmSync(path.join(skills, 'technical-writing/agents/openai.yaml'));
    edit('kotlin-gradle-validation/agents/openai.yaml', text => text.replace('false', 'true'));
  }, ['kotlin-gradle-validation', 'technical-writing'].map(name =>
    `source/skills/${name}/agents/openai.yaml: policy.allow_implicit_invocation: skill.json declares EXPLICIT_ONLY, which requires \`allow_implicit_invocation: false\``));
});

test('rejects an implicit skill that either host encoding blocks', t => {
  validates(t, edit => edit('technical-writing/skill.json', implicit), [
    'source/skills/technical-writing/SKILL.md: description: skill.json declares IMPLICIT, which forbids the opening `Explicit-only:`',
    'source/skills/technical-writing/SKILL.md: disable-model-invocation: skill.json declares IMPLICIT, which forbids `disable-model-invocation: true`',
    'source/skills/technical-writing/agents/openai.yaml: policy.allow_implicit_invocation: skill.json declares IMPLICIT, which forbids `allow_implicit_invocation: false`',
  ]);
});

test('an implicit skill that becomes explicit-only needs its description and both host encodings', t => {
  validates(t, edit => edit('tdd/skill.json', explicitOnly), [
    ...['slice-owner', 'proof-reviewer'].map(agent => `source/plugins/software-engineering/plugin.json: PRELOAD_EXPLICIT_ONLY: `
      + `agent ${agent} of plugin software-engineering preloads tdd, whose skill.json declares EXPLICIT_ONLY`),
    'source/skills/tdd/SKILL.md: description: skill.json declares EXPLICIT_ONLY, which requires the opening `Explicit-only:`',
    'source/skills/tdd/SKILL.md: disable-model-invocation: skill.json declares EXPLICIT_ONLY, which requires `disable-model-invocation: true`',
    'source/skills/tdd/agents/openai.yaml: policy.allow_implicit_invocation: skill.json declares EXPLICIT_ONLY, which requires `allow_implicit_invocation: false`',
  ]);
});

test('rejects a skill without its facts instead of assuming a default', t => {
  validates(t, (_, skills) => fs.rmSync(path.join(skills, 'tdd/skill.json')), [
    'source/skills/tdd/skill.json: missing; every skill declares its facts',
  ]);
});

test('rejects facts outside the schema and names the field', t => {
  validates(t, edit => {
    edit('ast-grep/skill.json', text => text.replace('"IMPLICIT"', '"SOMETIMES"'));
    edit('cli-creator/skill.json', text => text.replace('"governs"', '"owner": "x", "governs"'));
    edit('directory-design/skill.json', text => text.replace('"invocation": "IMPLICIT",', ''));
    edit('lsp-management/skill.json', text => text.slice(0, -3));
  }, [
    'source/skills/ast-grep/skill.json: invocation: must be equal to one of the allowed values: IMPLICIT, EXPLICIT_ONLY',
    'source/skills/cli-creator/skill.json: owner: is not a declared field',
    'source/skills/directory-design/skill.json: invocation: is required',
    'source/skills/lsp-management/skill.json: is not valid JSON',
  ]);
});

test('rejects a governed action whose example misses its pattern', t => {
  /** @param {object[]} governs */
  const governing = (...governs) => /** @param {string} text */ text => JSON.stringify({ ...JSON.parse(text), governs });
  validates(t, edit => {
    edit('kotlin-review/skill.json', governing(
      { action: 'EDIT', pattern: '\\.kts?$', example: 'src/main/kotlin/orders/Order.kt' },
      { action: 'EDIT', pattern: '\\.kts?$', example: 'src/main/java/orders/Order.java' }));
    edit('lsp-management/skill.json', governing({ action: 'COMMAND', pattern: '(', example: 'ls' }));
  }, [
    'source/skills/kotlin-review/skill.json: governs.1.example: `src/main/java/orders/Order.java` does not match `\\.kts?$`',
    'source/skills/lsp-management/skill.json: governs.0.pattern: `(` is not a regular expression',
  ]);
});

// One row for each way out of the subset. `test_governs_conformance.py` compares the whole subset with xchg.
/** @type {readonly (readonly [string, string])[]} */
const unportable = [
  ['src/(?=main)', '`src/(?=main)` leaves the portable subset of xchg at `(?=main)`'],
  ['(ab)+', '`(ab)+` leaves the portable subset of xchg at `)+`'],
  ['a\\Bb', '`a\\Bb` leaves the portable subset of xchg at `\\Bb`'],
  ['a*b*c*d*e*f*g*', '`a*b*c*d*e*f*g*` has 7 unbounded repeats; the portable subset of xchg allows 6'],
  ['a'.repeat(257), `\`${'a'.repeat(257)}\` is longer than 256 characters`],
];
test('rejects a governed pattern outside the portable subset and names the construct', t => {
  validates(t, edit => edit('kotlin-review/skill.json', text => JSON.stringify({ ...JSON.parse(text),
    governs: unportable.map(([pattern], index) => ({ action: 'EDIT', pattern, example: `src/main${index}` })) })),
  unportable.map(([, message], index) => `source/skills/kotlin-review/skill.json: governs.${index}.pattern: ${message}`));
});

test('rejects an example that is not one short line of printable ASCII', t => {
  validates(t, edit => edit('kotlin-review/skill.json', text => JSON.stringify({ ...JSON.parse(text), governs: [
    { action: 'EDIT', pattern: 'a', example: 'caf\u00e9' },
    { action: 'EDIT', pattern: 'a', example: 'a'.repeat(257) },
  ] })), [
    'source/skills/kotlin-review/skill.json: governs.0.example: `caf\u00e9` is not one line of printable ASCII',
    `source/skills/kotlin-review/skill.json: governs.1.example: \`${'a'.repeat(257)}\` is longer than 256 characters`,
  ]);
});

// A search that backtracks needs an estimated 40 minutes for this pair, so the time limit of `validate` stops it.
test('rejects an example that a costly pattern misses', t => {
  const example = `${'a'.repeat(255)}!`;
  const pattern = '^a*a*a*a*a*a*$';
  validates(t, edit => edit('kotlin-review/skill.json', text => JSON.stringify({ ...JSON.parse(text), governs: [
    { action: 'EDIT', pattern, example },
  ] })), [`source/skills/kotlin-review/skill.json: governs.0.example: \`${example}\` does not match \`${pattern}\``]);
});

test('a leading (?i) ignores case in the validator and in the discovery grader', t => {
  validates(t, edit => edit('kotlin-review/skill.json', text => JSON.stringify({ ...JSON.parse(text), governs: [
    { action: 'EDIT', pattern: '(?i)^readme', example: 'README.md' },
  ] })), []);
  assert.equal(firstGoverned([{ kind: 'edit', pattern: '(?i)^readme', example: 'README.md' }], [{ kind: 'edit', path: 'README.md' }]), 0);
});

test('rejects two governed actions of one skill with the same example', t => {
  const example = 'src/main/kotlin/orders/Order.kt';
  validates(t, edit => edit('kotlin-review/skill.json', text => JSON.stringify({ ...JSON.parse(text), governs: [
    { action: 'EDIT', pattern: '\\.kts?$', example },
    { action: 'EDIT', pattern: 'orders', example },
  ] })), [
    'source/skills/kotlin-review/skill.json: governs.1.example: `src/main/kotlin/orders/Order.kt` repeats the example of governs.0; give each entry its own example',
  ]);
});

test('the schema and the declared types name the same alternatives', () => {
  /** @type {Record<SkillInvocation, true>} */
  const invocations = { IMPLICIT: true, EXPLICIT_ONLY: true };
  const schema = JSON.parse(fs.readFileSync(path.join(root, 'source/schemas/primitives/skill-facts.schema.json'), 'utf8'));
  /** @type {Record<GovernedActionFact['action'], true>} */
  const actions = { EDIT: true, COMMAND: true };
  assert.deepEqual(schema.properties.invocation.enum, Object.keys(invocations));
  assert.deepEqual(schema.properties.governs.items.properties.action.enum, Object.keys(actions));
});

test('the skill template holds facts that load without an edit', t => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'skill-template-'));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  fs.copyFileSync(path.join(root, 'source/templates/primitives/skill/skill.json.tmpl'), path.join(directory, 'skill.json'));
  assert.deepEqual(loadSkillFacts(directory), {
    type: 'SKILL_FACTS_LOADED',
    facts: { type: 'SKILL_FACTS', schemaVersion: 1, invocation: 'IMPLICIT', governs: [] },
  });
});

test('rejects a host encoding that it cannot read exactly', t => {
  validates(t, edit => {
    edit('technical-writing/SKILL.md', text => text.replace('disable-model-invocation: true', 'disable-model-invocation: yes'));
    edit('kotlin-gradle-validation/agents/openai.yaml', () => 'policy: {allow_implicit_invocation: false}\n');
  }, [
    'source/skills/kotlin-gradle-validation/agents/openai.yaml: policy.allow_implicit_invocation: cannot read `policy: {allow_implicit_invocation: false}`; write a block `policy:` with `allow_implicit_invocation: true` or `false`',
    'source/skills/technical-writing/SKILL.md: disable-model-invocation: cannot read `disable-model-invocation: yes`; write `disable-model-invocation: true` or `false`',
  ]);
});

// An implicit sidecar beside a key that blocks the model: a reader that finds no frontmatter would accept the pair.
const blocked = '---\nname: directory-design\ndescription: Use when introducing or reorganizing a directory layout.\ndisable-model-invocation: true\n---\n\n# Body\n';
/** @type {readonly (readonly [string, string, string])[]} */
const inexactFences = [
  ['no opening fence', blocked.slice(4), 'the first line must be exactly `---`'],
  ['a trailing space on the opening fence', blocked.replace('---\n', '--- \n'), 'the first line must be exactly `---`'],
  ['a carriage return on the opening fence', blocked.replace('---\n', '---\r\n'), 'it contains a carriage return; use line feeds'],
  ['no closing fence', blocked.replace('true\n---\n', 'true\n'), 'no line closes it with `---`'],
  ['a trailing space on the closing fence', blocked.replace('true\n---\n', 'true\n--- \n'), 'the closing line must be exactly `---`'],
  ['an exact fence after an inexact one', blocked.replace('true\n---\n', 'true\n--- \n\n---\n'), 'the closing line must be exactly `---`'],
  ['a carriage return on the closing fence', blocked.replace('true\n---\n', 'true\n---\r\n'), 'it contains a carriage return; use line feeds'],
  ['a lone carriage return between fields', blocked.replace('\ndisable-', '\rdisable-'), 'it contains a carriage return; use line feeds'],
  ['carriage returns on every line', blocked.replaceAll('\n', '\r\n'), 'it contains a carriage return; use line feeds'],
];
for (const [label, text, reason] of inexactFences) {
  test(`rejects a SKILL.md with ${label}`, t => {
    const { status, output, findings } = validate(t, edit => edit('directory-design/SKILL.md', () => text));
    assert.equal(status, 1, output);
    assert.ok(findings.includes(`ERROR source/skills/directory-design/SKILL.md: frontmatter: UNREADABLE: ${reason}`), output);
  });
  test(`the host comparison reads no policy from a SKILL.md with ${label}`, t => {
    const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'skill-host-'));
    t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
    fs.writeFileSync(path.join(directory, 'SKILL.md'), text);
    assert.deepEqual(hostInvocationIssues(directory, 'IMPLICIT'), [
      { file: 'SKILL.md', field: 'frontmatter', message: `UNREADABLE: ${reason}` },
    ]);
  });
}

test('the frontmatter ends at its closing fence', t => {
  validates(t, edit => edit('directory-design/SKILL.md', text => `${text}\n--- \r\n---\ndisable-model-invocation: true\n---\n`), []);
});

// Each line sits first in the frontmatter of an implicit skill, where a YAML parser can read a policy that `skill.json` denies.
/** @type {readonly string[]} */
const inexactLines = [
  ...['disable-model-invocation', 'user-invocable'].flatMap(key => [
    `"${key.replace('-', '\\u002d')}": true`,
    `'${key}': true`,
    `&a ${key}: true`,
    `!!str ${key}: true`,
    `? ${key}`,
    `<<: {${key}: true}`,
    `{${key}: true}`,
    `${key.replace(/\b[a-z]/gu, first => first.toUpperCase())}: true`,
    `${key} : true`,
    `  ${key}: true`,
  ]),
  'user-invocable: true',
  'user-invocable:',
  'disable-model-invocation:true',
  'license: MIT',
  '# comment',
  '...',
];
/**
 * @param {number} number
 * @param {string} line
 */
const rejectedLine = (number, line) =>
  `line ${number}: \`${line}\` must be one of the plain keys \`name\`, \`description\`, \`disable-model-invocation\`, used once, as \`key: value\``;
for (const line of inexactLines) {
  test(`rejects the skill frontmatter line ${JSON.stringify(line)}`, t => {
    validates(t, edit => edit('directory-design/SKILL.md', text => text.replace('---\n', `---\n${line}\n`)), [
      `source/skills/directory-design/SKILL.md: frontmatter: ${rejectedLine(2, line)}`,
    ]);
  });
}

test('rejects a line break that only some YAML parsers read inside a value', t => {
  const line = 'name: directory-design\u0085disable-model-invocation: true';
  validates(t, edit => edit('directory-design/SKILL.md', text => text.replace('name: directory-design', line)), [
    ...['adaptable.marketplace.json', 'plugins/software-engineering/plugin.json'].map(owner =>
      `source/${owner}: skill directory-design path skills/directory-design has frontmatter name <missing>`),
    `source/skills/directory-design/SKILL.md: frontmatter: ${rejectedLine(2, line)}`,
  ]);
});

test('rejects a repeated skill frontmatter key at its second line', t => {
  validates(t, edit => edit('technical-writing/SKILL.md', text => text.replace('disable-model-invocation: true\n', '$&$&')), [
    `source/skills/technical-writing/SKILL.md: frontmatter: ${rejectedLine(5, 'disable-model-invocation: true')}`,
  ]);
});

// A YAML parser rejects each value, or reads something other than the rest of the line.
/** @type {readonly (readonly [string, string])[]} */
const inexactValues = [
  ['Explicit-only: use it.', 'has a colon that YAML reads as the end of a key; write the value in double quotes'],
  ['Use it for issue #1.', 'has a `#` that YAML reads as the start of a comment; write the value in double quotes'],
  ['true', 'is not text in every YAML parser; write the value in double quotes'],
  ['[Use, it]', 'is not text in every YAML parser; write the value in double quotes'],
  ['"Use it\\n."', 'must close its double quote at the end of the line and escape only `\\"` and `\\\\`'],
  ["'Use the owner's skill.'", "must close its single quote at the end of the line and write each inner one as `''`"],
];
for (const [value, reason] of inexactValues) {
  test(`rejects the frontmatter value ${value}`, t => {
    const line = `description: ${value}`;
    /** @param {string} text */
    const described = text => text.replace(/^description: .*$/mu, () => line);
    const { status, output, findings } = validate(t, (edit, skills) => {
      edit('directory-design/SKILL.md', described);
      const agent = path.join(skills, '../agents/impact-scout.agent.md');
      fs.writeFileSync(agent, described(fs.readFileSync(agent, 'utf8')));
    });
    assert.equal(status, 1, output);
    assert.ok(findings.includes(`ERROR source/skills/directory-design/SKILL.md: frontmatter: line 3: \`${line}\` ${reason}`), output);
    assert.ok(findings.includes(`ERROR source/agents/impact-scout.agent.md: invalid agent frontmatter: line 3: \`${line}\` ${reason}`), output);
  });
}

test('the opening of a quoted description is read without its quotes', t => {
  validates(t, edit => edit('technical-writing/SKILL.md', text => text.replace(/^description: "(.*)"$/mu, "description: '$1'")), []);
});

test('an implicit skill may state the policy that it already has', t => {
  validates(t, edit => edit('directory-design/SKILL.md', text => text.replace('---\n', '---\ndisable-model-invocation: false\n')), []);
});

test('the source graph guide lists the frontmatter keys that the validator accepts', () => {
  const guide = fs.readFileSync(path.join(root, 'guidance/source-graph.md'), 'utf8').replace(/\s+/gu, ' ');
  const [, listed = ''] = guide.match(/The only frontmatter keys are ([^.]*)\./u) ?? [];
  assert.deepEqual([...listed.matchAll(/`([^`]+)`/gu)].map(([, key]) => key), [...skillFrontmatterKeys]);
});

test('rejects a description whose opening disagrees with the declared invocation', t => {
  validates(t, edit => {
    edit('directory-design/SKILL.md', text => text.replace('description: "Use', 'description: "Explicit-only: use'));
    edit('technical-writing/SKILL.md', text => text.replace('Explicit-only: use', 'Use'));
  }, [
    'source/skills/directory-design/SKILL.md: description: skill.json declares IMPLICIT, which forbids the opening `Explicit-only:`',
    'source/skills/technical-writing/SKILL.md: description: skill.json declares EXPLICIT_ONLY, which requires the opening `Explicit-only:`',
  ]);
});
