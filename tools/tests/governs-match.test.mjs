import assert from 'node:assert/strict';
import test from 'node:test';
import { GovernedPattern } from '../governs-match.mjs';

/** @param {string} source */
function parsed(source) {
  const result = GovernedPattern.parse(source);
  if (result.type === 'NOT_PORTABLE') assert.fail(`${source} ${result.reason}`);
  return result.pattern;
}

// The rules of the search in xchg. JavaScript's own engine gives another answer for each row that a comment marks.
/** @type {readonly { pattern: string, found: string[], absent: string[] }[]} */
const rules = [
  { pattern: 'b', found: ['abc'], absent: ['', 'ac', 'B'] },
  { pattern: '^a$', found: ['a', 'a\n'], absent: ['a\n\n', '\na', 'ab'] }, // `$` also matches before a final newline
  { pattern: 'a.c', found: ['abc', 'a\rc', 'a\u{1f600}c'], absent: ['a\nc', 'ac'] }, // only a newline stops `.`
  { pattern: '(?i)^k[A-C]$', found: ['Kb', 'kC'], absent: ['kd', '\u212ab'] }, // case covers ASCII only
  { pattern: '(?i)[^a]', found: ['b'], absent: ['A', 'a'] },
  { pattern: '(?i)[@`]', found: ['@', '`'], absent: ['[', '{'] },
  { pattern: '(?i)^@$', found: ['@'], absent: ['`'] },
  { pattern: '^[\\w-]+$', found: ['a-_9'], absent: ['a.b', '\u00e9'] },
  { pattern: '^[-.]$', found: ['-', '.'], absent: ['a'] },
  { pattern: '^[^\\W]$', found: ['a'], absent: ['-'] },
  { pattern: '^\\s$', found: [' ', '\t', '\v'], absent: ['\u00a0', 'a'] }, // so do spaces
  { pattern: '\\.\\/\\n', found: ['./\n'], absent: ['a/\n'] },
  { pattern: '\\bab\\b', found: ['ab', 'x ab.', '\u00e9ab'], absent: ['abc', 'cab'] },
  { pattern: '^a{2}$', found: ['aa'], absent: ['a', 'aaa'] },
  { pattern: '^a{2,}?b', found: ['aab', 'aaaab'], absent: ['ab'] },
  { pattern: '^a{1,3}$', found: ['a', 'aaa'], absent: ['', 'aaaa'] },
  { pattern: '^a{0}b??$', found: ['', 'b'], absent: ['a'] },
  { pattern: '^(ab|c)?(?:|d)e+?$', found: ['e', 'abde', 'cee'], absent: ['abce', 'ab'] },
  { pattern: '^a|b$', found: ['ax', 'xb'], absent: ['xa', 'bx'] },
];
for (const { pattern, found, absent } of rules) {
  test(`searches \`${pattern}\` as xchg does`, () => {
    const program = parsed(pattern);
    assert.deepEqual([...found, ...absent].filter(text => program.search(text).found), found);
  });
}

test('refuses the structures that the grammar alone does not refuse', () => {
  for (const source of ['(', ')', '(a|b', 'a)', '[b-a]', 'a{2,1}'])
    assert.deepEqual(GovernedPattern.parse(source), { type: 'NOT_PORTABLE', reason: 'is not a regular expression' }, source);
});

// Each text ends in the one character that a run of `a` misses, so an engine that backtracks tries every split.
// `test_governs_conformance.py` holds the costly pairs of xchg to the same bound.
test('visits at most (pattern length + 1) × (text length + 1) positions', () => {
  const text = `${'a'.repeat(255)}!`;
  for (const source of ['', '^a*a*a*a*a*a*$', '^a*?a*?a*?a*?a*?a*?$', '(|(|(|(|)?)?)?)?', '^$'.repeat(128), 'a{999}'.repeat(42)]) {
    const { visits } = parsed(source).search(text);
    assert.ok(visits <= (source.length + 1) * (text.length + 1), `${source}: ${visits}`);
  }
  assert.deepEqual(parsed('^a*a*a*a*a*a*$').search(text), { found: false, visits: 9 * 257 });
});
