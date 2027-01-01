// The skills that an agent preloads: the one authored form, and the rule that every plugin with the agent holds them.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { agentFrontmatterKeys } from '../frontmatter.mjs';
import { root, sourceFixture } from './fixtures/projection-source.mjs';

const owner = 'source/agents/slice-owner.agent.md';
const authored = '\nskills:\n  - tdd\n  - type-driven-design\n';

/**
 * The findings of the validator on a copy of the source that `mutate` changed.
 * @param {import('node:test').TestContext} t
 * @param {(repo: string) => void} mutate
 */
function findings(t, mutate) {
  const { repo } = sourceFixture(t);
  mutate(repo);
  const result = spawnSync(process.execPath, [path.join(root, 'tools/validate-source-graph.mjs'), '--repo', repo], { encoding: 'utf8' });
  const found = result.stderr.split('\n').filter(Boolean);
  assert.equal(result.status, found.length ? 1 : 0, result.stdout + result.stderr);
  return [...new Set(found)];
}

/** @param {string} skills the text that takes the place of the authored list of the slice owner */
const listing = skills => /** @param {string} repo */ repo => {
  const file = path.join(repo, owner);
  const text = fs.readFileSync(file, 'utf8');
  assert.ok(text.includes(authored));
  fs.writeFileSync(file, text.replace(authored, () => skills));
};

/** @param {string} repo @param {string} relative @param {(value: any) => void} transform */
function editJson(repo, relative, transform) {
  const file = path.join(repo, relative);
  const value = JSON.parse(fs.readFileSync(file, 'utf8'));
  transform(value);
  fs.writeFileSync(file, JSON.stringify(value));
}

const form = 'PRELOAD_FORM: write `skills:` once, then each skill on a line of its own, as `  - name`';
/** @type {readonly (readonly [string, string, readonly (readonly [number, string])[]])[]} */
const wrongForms = [
  ['a comma-separated scalar', 'skills: tdd, type-driven-design', [[5, 'skills: tdd, type-driven-design']]],
  ['one scalar', 'skills: tdd', [[5, 'skills: tdd']]],
  ['a list in brackets', 'skills: [tdd]', [[5, 'skills: [tdd]']]],
  ['no name', 'skills:', [[5, 'skills:']]],
  ['a quoted key', '"skills":\n  - tdd', [[5, '"skills":'], [6, '  - tdd']]],
  ['a quoted name', 'skills:\n  - "tdd"', [[5, 'skills:'], [6, '  - "tdd"']]],
  ['another indent', 'skills:\n  - tdd\n    - type-driven-design', [[7, '    - type-driven-design']]],
  ['a name in the form of a plugin', 'skills:\n  - tdd\n  - software-engineering:tdd', [[7, '  - software-engineering:tdd']]],
  ['a name that YAML reads as a boolean', 'skills:\n  - tdd\n  - yes', [[7, '  - yes']]],
  ['a second key', 'skills:\n  - tdd\nskills:\n  - type-driven-design', [[7, 'skills:'], [8, '  - type-driven-design']]],
];
for (const [name, skills, lines] of wrongForms) {
  test(`rejects a preload list with ${name}`, t => {
    assert.deepEqual(findings(t, listing(`\n${skills}\n`)), lines.map(([number, text]) =>
      `ERROR ${owner}: invalid agent frontmatter: line ${number}: \`${text}\` ${form}`));
  });
}

const software = 'ERROR source/plugins/software-engineering/plugin.json';

test('rejects a preload of an unknown skill, with the agent, the skill, and the plugin', t => {
  assert.deepEqual(findings(t, listing('\nskills:\n  - tdd\n  - test-first\n')), [
    `${software}: PRELOAD_NOT_COMPOSED: agent slice-owner preloads test-first, which is no skill of plugin software-engineering`]);
});

test('rejects a preload that one of two plugins with the agent does not compose', t => {
  assert.deepEqual(findings(t, repo => editJson(repo, 'source/plugins/repository-knowledge/plugin.json', plugin => {
    plugin.agents.push({ type: 'AGENT', name: 'impact-scout', path: 'agents/impact-scout.agent.md', source: { type: 'LOCAL_SOURCE', path: './' } });
  })), ['ERROR source/plugins/repository-knowledge/plugin.json: PRELOAD_NOT_COMPOSED: agent impact-scout preloads semantic-ratchet, which is no skill of plugin repository-knowledge']);
});

test('accepts an agent without a list in two plugins', t => {
  assert.deepEqual(findings(t, repo => editJson(repo, 'source/plugins/repository-knowledge/plugin.json', plugin => {
    plugin.agents.push({ type: 'AGENT', name: 'schema-type-enforcer', path: 'agents/schema-type-enforcer.agent.md', source: { type: 'LOCAL_SOURCE', path: './' } });
  })), []);
});

test('rejects a preload that the list repeats', t => {
  assert.deepEqual(findings(t, listing('\nskills:\n  - tdd\n  - type-driven-design\n  - tdd\n')), [
    `${software}: PRELOAD_REPEATED: agent slice-owner of plugin software-engineering preloads tdd more than once`]);
});

test('rejects a preload of a skill that the model cannot invoke', t => {
  const skill = 'source/skills/tdd';
  assert.deepEqual(findings(t, repo => {
    editJson(repo, `${skill}/skill.json`, facts => { facts.invocation = 'EXPLICIT_ONLY'; });
    fs.mkdirSync(path.join(repo, skill, 'agents'), { recursive: true });
    fs.writeFileSync(path.join(repo, skill, 'agents/openai.yaml'), 'policy:\n  allow_implicit_invocation: false\n');
    const file = path.join(repo, skill, 'SKILL.md');
    fs.writeFileSync(file, fs.readFileSync(file, 'utf8').replace(/^description: (.*)$/mu,
      'description: "Explicit-only: $1"\ndisable-model-invocation: true'));
  }).filter(finding => finding.includes('PRELOAD')), ['slice-owner', 'proof-reviewer'].map(agent =>
    `${software}: PRELOAD_EXPLICIT_ONLY: agent ${agent} of plugin software-engineering preloads tdd, whose skill.json declares EXPLICIT_ONLY`));
});

test('rejects an agent that states a model, because a model name belongs to one host', t => {
  assert.deepEqual(findings(t, listing(`\nmodel: sonnet${authored}`)),
    [`ERROR ${owner}: invalid agent frontmatter: line 5: \`model: sonnet\` must be one of the plain keys \`name\`, \`description\`, \`delegation\`, used once, as \`key: value\``]);
});

test('the source graph guide lists the keys that the frontmatter of an agent can hold', () => {
  const guide = fs.readFileSync(path.join(root, 'guidance/source-graph.md'), 'utf8').replace(/\s+/gu, ' ');
  const [, listed = ''] = guide.match(/The frontmatter keys of an agent are ([^.]*)\./u) ?? [];
  assert.deepEqual([...listed.matchAll(/`([^`]+)`/gu)].map(([, key]) => key), [...agentFrontmatterKeys]);
});
