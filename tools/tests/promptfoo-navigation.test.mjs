import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { ARMS, GUIDANCE, buildNavigationTests, gradeNavigation, keyAccess, navigationCases, parseSession, taskText } from '../promptfoo/navigation-suite.mts';

const measured = { context: 9000, usd: 0.02 };
/** @param {(typeof navigationCases)[number]} item @param {readonly string[]} answer */
const grade = (item, answer) => gradeNavigation(item, JSON.stringify(answer), measured);

test('each key passes, and a changed value, a changed order and a missing value fail', () => {
  for (const item of navigationCases) {
    const [first, second, third] = item.expected;
    assert.equal(grade(item, item.expected).pass, true, item.id);
    for (const wrong of [['other', second, third], [second, first, third], [first, second]]) {
      const result = grade(item, wrong);
      assert.equal(result.pass, false, item.id);
      assert.deepEqual(result.namedScores, { exact: 0, ...measured });
    }
  }
  const [item] = navigationCases;
  assert.ok(item);
  assert.equal(gradeNavigation(item, 'I do not know', measured).pass, false);
  assert.equal(gradeNavigation(item, `Here: ${JSON.stringify(item.expected)}`, measured).pass, true);
});

test('a wildcard is part of the value, and Markdown emphasis is not', () => {
  const item = navigationCases.find(({ expected }) => expected[0] === '*.hook.json');
  assert.ok(item);
  const [, second, third] = item.expected;
  assert.equal(grade(item, ['.hook.json', second, third]).pass, false);
  assert.equal(grade(item, ['**`*.hook.json`**', second, third]).pass, true);
});

test('no prompt shows its key, and the design plans every case once', () => {
  for (const item of navigationCases) {
    for (const value of item.expected) assert.ok(!taskText(item).includes(value), `${item.id}: ${value}`);
  }
  const design = JSON.parse(readFileSync(new URL('../../source/evals/promptfoo/navigation-design.json', import.meta.url), 'utf8'));
  assert.deepEqual(Object.keys(design.arms), [...ARMS]);
  const planned = Object.entries(design.strata).flatMap(([name, { cases }]) => cases.map((/** @type {string} */ id) => `${name} ${id}`));
  const held = buildNavigationTests().map(({ metadata }) => `${metadata.stratum} ${metadata.caseId}`);
  assert.deepEqual(planned.toSorted(), held.toSorted());
  assert.equal(GUIDANCE.source, '');
});

test('the context is the last request, and a run without a result gives no session', () => {
  const turn = (/** @type {number} */ read) => JSON.stringify({ type: 'assistant', message: {
    usage: { input_tokens: 1, cache_creation_input_tokens: 10, cache_read_input_tokens: read, output_tokens: 5 },
    content: [{ type: 'tool_use', name: 'Read', input: { file_path: 'a.md' } }] } });
  const end = JSON.stringify({ type: 'result', result: '[]', total_cost_usd: 0.5, permission_denials: [{}] });
  assert.deepEqual(parseSession([turn(100), turn(200), end].join('\n')),
    { reply: '[]', usd: 0.5, denied: 1, context: 216, calls: Array(2).fill('Read {"file_path":"a.md"}') });
  assert.equal(parseSession(turn(100)), undefined);
});

test('a session that names the checkout with the key is found', () => {
  const key = new URL('../../source/evals/promptfoo/navigation.json', import.meta.url).pathname;
  assert.equal(keyAccess(['Read {"file_path":"docs/projection.md"}']), undefined);
  for (const call of [`Bash {"command":"cat ${key}"}`, 'Grep {"path":"source/evals/promptfoo/navigation.json"}']) {
    assert.equal(keyAccess(['Read {}', call]), call);
  }
});
