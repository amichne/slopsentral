import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { loadInstructionContext, readUserInstructions } from '../../source/hooks/amp/instruction-context.mjs';

// The characters that the loader removes from both ends of a file's text.
const EDGE_CHARACTERS = '\u0009\u000a\u000b\u000c\u000d\u0020\u0085\u00a0\u1680'
  + '\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a'
  + '\u2028\u2029\u202f\u205f\u3000';

test('the instruction loader removes one mark and the listed edge characters from each file', t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'instruction-edges-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const file = path.join(root, 'policy.md');
  for (const [content, text] of /** @type {const} */ ([
    ['\ufeffRule.\n', 'Rule.'],
    ['\ufeff\ufeffRule.', '\ufeffRule.'],
    [' \ufeffRule.\ufeff ', '\ufeffRule.\ufeff'],
    [`${EDGE_CHARACTERS}Rule.${EDGE_CHARACTERS}`, 'Rule.'],
    [`A${EDGE_CHARACTERS}B`, `A${EDGE_CHARACTERS}B`],
    ['\u001cRule.\u001f', '\u001cRule.\u001f'],
  ])) {
    fs.writeFileSync(file, content);
    assert.deepEqual(readUserInstructions(file), { text, warning: null });
    assert.deepEqual(loadInstructionContext(root, ['policy.md']), { blocks: [text], warning: null });
  }
  fs.writeFileSync(file, '\ufeff');
  assert.deepEqual(readUserInstructions(file), { text: '', warning: null });
  assert.throws(() => loadInstructionContext(root, ['policy.md']), { code: 'INVALID_POLICY' });
});
