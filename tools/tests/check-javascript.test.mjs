import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import test from 'node:test';
import { discover, typeCheck } from '../check-javascript.mjs';

const root = path.resolve(import.meta.dirname, '../..');
const layout = { options: 'tools/tsconfig.json', browser: 'tools/browser.json', excluded: ['wrong/on-purpose.ts'] };
const wrong = `/** @type {number} */\nexport const count = 'one';\n`;

/**
 * @param {string} directory
 * @param {string} file
 * @param {string} text
 */
function write(directory, file, text) {
  fs.mkdirSync(path.dirname(path.join(directory, file)), { recursive: true });
  fs.writeFileSync(path.join(directory, file), text);
}

/** @param {import('node:test').TestContext} t */
function repository(t) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'check-javascript-test-'));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  execFileSync('git', ['init', '-q'], { cwd: directory });
  write(directory, layout.options, fs.readFileSync(path.join(root, 'tools/tsconfig.json'), 'utf8'));
  write(directory, layout.browser, JSON.stringify({
    extends: './tsconfig.json', compilerOptions: { lib: ['ES2023', 'DOM'], types: [] }, files: ['../page/view.js'],
  }));
  write(directory, 'page/view.js', `window.document.title = 'page';\n`);
  write(directory, 'app/main.mjs', 'export const count = 1;\n');
  write(directory, 'wrong/on-purpose.ts', `export const count: number = 'one';\n`);
  write(directory, '.gitattributes', '/generated/** linguist-generated\n');
  write(directory, 'generated/copy.mjs', wrong);
  return directory;
}

/** @param {string} directory */
function check(directory) {
  const found = discover(directory, layout);
  if (found.type === 'UNCHECKABLE') return { passed: false, report: found.reasons.join('\n') };
  const results = found.programs.map(program => typeCheck(directory, program));
  return { passed: results.every(result => result.status === 0), report: results.map(result => result.stdout + result.stderr).join('') };
}

test('a correct repository passes, without its generated files and its programs that are wrong on purpose', t => {
  assert.deepEqual(check(repository(t)), { passed: true, report: '' });
});

for (const [file, text, message] of /** @type {const} */ ([
  ['new/place/module.mjs', wrong, /TS2322/],
  ['app/fixtures/data.cjs', `/** @type {number} */\nconst count = 'one';\nmodule.exports = count;\n`, /TS2322/],
  ['app/plain.js', wrong, /TS2322/],
  ['app/typed.mts', `export const count: number = 'one';\n`, /TS2322/],
  ['.hidden/hook.mjs', wrong, /TS2322/],
  ['node/untyped.mjs', 'export const same = value => value;\n', /TS7006/],
  ['app/in-node.mjs', 'window.close();\n', /TS2304/],
  ['app/main.d.mts', 'export const count: Missing;\n', /declaration file/],
  ['app/quiet.mjs', `// @ts-${'nocheck'}\n${wrong}`, /suppression/],
  ['app/quiet-line.mjs', `/* A comment.\n @ts-${'ignore'} */\nexport const count = 1;\n`, /suppression/],
  ['bin/command', `#!/usr/bin/env node\n${wrong}`, /JavaScript suffix/],
])) {
  test(`a wrong program cannot escape the type check: ${file}`, t => {
    const directory = repository(t);
    write(directory, file, text);
    const { passed, report } = check(directory);
    assert.equal(passed, false);
    assert.ok(report.includes(file), report);
    assert.match(report, message);
  });
}

test('a declaration file cannot hide the module beside it', t => {
  const directory = repository(t);
  write(directory, 'app/main.mjs', wrong);
  write(directory, 'app/main.d.mts', 'export const count: number;\n');
  assert.match(check(directory).report, /app\/main\.d\.mts: .*declaration file/);
});

test('a list entry that names no file stops the check', t => {
  const directory = repository(t);
  fs.rmSync(path.join(directory, 'wrong'), { recursive: true });
  fs.rmSync(path.join(directory, 'page'), { recursive: true });
  const { report } = check(directory);
  assert.match(report, /wrong\/on-purpose\.ts: excluded/);
  assert.match(report, /page\/view\.js: in tools\/browser\.json/);
});

test('an empty repository and a directory without Git stop the check', t => {
  const directory = repository(t);
  fs.rmSync(path.join(directory, 'app'), { recursive: true });
  assert.match(check(directory).report, /found no JavaScript file/);
  fs.rmSync(path.join(directory, '.git'), { recursive: true });
  assert.throws(() => check(directory), /git ls-files failed/);
});
