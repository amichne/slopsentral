import assert from 'node:assert/strict';
import test from 'node:test';
import { contextMap, sections } from '../context-map.mjs';

const skill = 'source/skills/skill-primitive-authoring';
const doc = `${skill}/references/progressive-disclosure.md`;
const all = contextMap();

test('the starter indexes configured plugins and leaves examples for branch lookup', () => {
  const starter = all();
  assert.ok(starter.trimEnd().split('\n').length <= 100);
  assert.ok(Buffer.byteLength(starter) <= 10000);
  assert.doesNotMatch(starter, /#example-/);
  assert.match(starter, /source\/instructions\/agent-conduct.md/);
  assert.match(starter, /skill-primitive-authoring #contract #workflow/);
  const selected = contextMap(['repository-knowledge']);
  assert.doesNotMatch(selected(), /skill-primitive-authoring/);
  assert.throws(() => selected('read', doc + '#progressive-disclosure'), /Unknown address/);
  assert.throws(() => contextMap(['missing']), /Unknown plugin/);
});

test('read inherits prerequisites, ignores fenced headings and omits siblings and metadata', () => {
  const branch = all('outline', doc + '#structure-a-bounded-read');
  assert.equal(branch.trim().split('\n').length, 3);
  const sample = all('read', doc + '#example-address-a-task');
  assert.match(sample, /384 o200k_base/);
  assert.match(sample, /# Build reports/);
  assert.doesNotMatch(sample, /#surface\/references|Find a category|Naming Rules/);
  assert.throws(() => all('read', doc + '#build-reports'), /Unknown address/);
});

test('nearest namespace wins, siblings reset, any tag matches once', () => {
  const address = doc + '#example-address-a-task';
  const tags = all('tags', address);
  assert.match(tags, /#surface\/references/);
  assert.match(tags, /#topic\/authoring\/layout\/addresses/);
  assert.doesNotMatch(tags, /layout\/sections/);
  assert.match(all('tags', doc + '#details-find-a-category'), /layout\/sections/);
  const results = all('search', '#KIND/EXAMPLE', 'topic/authoring/layout');
  assert.equal(results.split(address).length, 2);
  assert.match(results, /#example-check-routing-fixtures/);
  assert.equal(all('search', 'topic/author'), '0–0 of 0\n');
});

test('limits reject overflow and pagination discloses remaining matches', () => {
  assert.throws(() => contextMap([], { maxTags: 1 }), /vocabulary/);
  assert.throws(() => contextMap([], { perSection: 1 }), /too many tags/);
  assert.throws(() => contextMap([], { limit: 101 }), /Invalid limits/);
  const page = contextMap(['developer-tooling'], { limit: 1, offset: 1 });
  assert.match(page('tags'), /^2–2 of \d+ \| next --offset 2/);
});

test('line, token and byte limits reject complete responses without clipping', () => {
  /** @param {string} text */
  const parse = text => sections('a.md', text, 'skill', true);
  assert.equal(parse('# A\n' + ' a'.repeat(380))[0]?.body, '# A\n' + ' a'.repeat(380) + '\n');
  const prefix = '# A\n' + 'x'.repeat(900) + '\n\n## B\n';
  const exact = prefix + 'y'.repeat(1791 - prefix.length);
  assert.equal(Buffer.byteLength(parse(exact)[1]?.body ?? ''), 1792);
  for (const text of [exact + 'y', '# A\n' + ' a'.repeat(381), '# A\n' + 'x\n'.repeat(24)]) {
    assert.throws(() => parse(text), /oversized/);
    assert.equal(sections('a.md', text, 'skill').at(-1)?.body, null);
  }
});

test('invalid headers, tags and unclosed examples fail validation', () => {
  for (const text of ['# A\n#topic//bad', '# A\n#Foo #foo', '# A\n## B\n## B', '# A\n### X',
    '# A\nbody\n## B\nbody\n### Unlabelled\ntext', '# A\n~~~sh\n~~~',
    '# A\nbody\n## B\nbody\n### Example — Open\n~~~sh']) {
    assert.throws(() => sections('a.md', text, 'skill', true));
  }
});
