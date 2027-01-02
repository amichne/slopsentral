import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { authored, blocksModel } from './fixtures/skill-policy.mjs';

const root = path.resolve(import.meta.dirname, '../..');
// Expected public composition, independent of the source manifests and projector.
const expected = {
  'software-engineering': ['type-driven-design', 'semantic-ratchet', 'structural-prevention', 'directory-design', 'portable-scripts', 'tdd', 'parallel-tracks', 'git-change-flow',
    'mise-project-tooling', 'github-ci-operations', 'issue-tracker-operations', 'pull-request-lifecycle'],
  'kotlin-engineering': ['kotlin-design-practices', 'kotlin-review', 'kotlin-application-stack',
    'negative-capability-proof', 'kotlin-gradle-validation', 'gradle-performance-engineering'],
  'intellij-plugin-development': ['intellij-plugin-delivery', 'intellij-platform-testing', 'intellij-psi-indexing'],
  'developer-tooling': ['python-tooling', 'cli-creator', 'skill-primitive-authoring', 'promptfoo-eval-construction', 'benchmark-design',
    'model-instruction-design', 'plugin-composition-authoring',
    'manage-json-schemas', 'openapi-contract-authoring', 'personal-setup-management', 'pkl-engineering',
    'lsp-management', 'ast-grep'],
  'repository-knowledge': ['code-knowledge-base',
    'controlled-technical-writing', 'technical-documentation', 'technical-writing', 'interactive-views', 'reviewable-artifacts'],
};
/** @param {string} file */
const read = file => JSON.parse(fs.readFileSync(file, 'utf8'));
/** @param {{ name: string }[] | undefined} entries */
const names = entries => (entries ?? []).map(entry => entry.name).sort();

test('the full plugins compose the expected skill catalog', () => {
  const market = read(path.join(root, 'source/adaptable.marketplace.json'));
  assert.deepEqual(names(market.plugins), Object.keys(expected).sort());
  assert.deepEqual(names(market.skills), [...new Set(Object.values(expected).flat())].sort());
  for (const [name, skills] of Object.entries(expected)) {
    const plugin = read(path.join(root, 'source/plugins', name, 'plugin.json'));
    assert.deepEqual(names(plugin.skills), [...skills].sort(), name);
  }
  const engineering = read(path.join(root, 'source/plugins/software-engineering/plugin.json'));
  assert.deepEqual(names(engineering.hooks),
    ['agent-conduct-context', 'generated-edit-guard', 'skill-route']);
});

/**
 * The policy of each skill in the form of one host. xchg writes it from the `invocation` of `skill.json`.
 * @type {Record<string, { projection: string | undefined, blocksModel: (skill: string) => boolean }>}
 */
const hosts = {
  '.agents/plugins': { projection: process.env.REUSE_CODEX_PROJECTION, blocksModel: skill => {
    const file = path.join(skill, 'agents/openai.yaml');
    return fs.existsSync(file) && /^  allow_implicit_invocation: false$/mu.test(fs.readFileSync(file, 'utf8'));
  } },
  '.github/plugin': { projection: process.env.REUSE_COPILOT_PROJECTION,
    blocksModel: skill => blocksModel(fs.readFileSync(path.join(skill, 'SKILL.md'), 'utf8')) },
};
for (const [prefix, { projection, blocksModel }] of Object.entries(hosts)) {
  test(`${prefix} exposes every skill through its full plugin`, { skip: !projection }, () => {
    assert.ok(projection);
    const directory = path.join(projection, prefix);
    const kotlinRoot = path.join(directory, 'kotlin-engineering');
    assert.equal(fs.existsSync(path.join(kotlinRoot, 'hooks')), false,
      'Kotlin packaging must not carry automatic hooks');
    const market = read(path.join(directory, 'marketplace.json'));
    assert.deepEqual(names(market.plugins), Object.keys(expected).sort());
    assert.ok(fs.readdirSync(directory, { recursive: true, encoding: 'utf8' }).every(file =>
      !file.split(path.sep).some(part => ['.pytest_cache', '.ruff_cache'].includes(part))),
    'published plugins exclude local assessment and test caches');
    for (const [name, skills] of Object.entries(expected)) {
      const actual = fs.readdirSync(path.join(directory, name, 'skills')).sort();
      assert.deepEqual(actual, [...skills].sort(), name);
      for (const skill of skills) {
        const shipped = path.join(directory, name, 'skills', skill);
        const source = path.join(root, 'source/skills', skill);
        assert.deepEqual(authored('SKILL.md', fs.readFileSync(path.join(shipped, 'SKILL.md'))),
          fs.readFileSync(path.join(source, 'SKILL.md')));
        assert.equal(blocksModel(shipped), read(path.join(source, 'skill.json')).invocation === 'EXPLICIT_ONLY', skill);
      }
    }
  });
}
