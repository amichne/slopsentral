import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { Ajv } from 'ajv';
import ajvFormats from 'ajv-formats';

// Match the release-please dependency bundled by the pinned GitHub action.
const require = createRequire(import.meta.url);
const { Version } = require('release-please/build/src/version.js');
const { GenericJson } = require('release-please/build/src/updaters/generic-json.js');
const { GenericToml } = require('release-please/build/src/updaters/generic-toml.js');
const { PackageJson } = require('release-please/build/src/updaters/node/package-json.js');
const { PackageLockJson } = require('release-please/build/src/updaters/node/package-lock-json.js');
const { ReleasePleaseManifest } = require('release-please/build/src/updaters/release-please-manifest.js');
const { GitHub } = require('release-please/build/src/github.js');
const { buildVersioningStrategy } = require('release-please/build/src/factories/versioning-strategy-factory.js');
const { parseConventionalCommits } = require('release-please/build/src/commit.js');
const { DefaultChangelogNotes } = require('release-please/build/src/changelog-notes/default.js');
const root = path.resolve(import.meta.dirname, '../..');
/** @typedef {{ type: 'json' | 'toml', path: string, jsonpath: string }} ExtraFile */
const config = JSON.parse(fs.readFileSync(path.join(root, 'release-please-config.json'), 'utf8'));

test('Release Please config conforms to the schema bundled with the pinned action dependency', () => {
  const schema = JSON.parse(fs.readFileSync(require.resolve('release-please/schemas/config.json'), 'utf8'));
  // Vendor schema composition is not strictTypes-compatible; enforce its actual validation rules.
  const ajv = new Ajv({ strict: false, allErrors: true });
  ajvFormats.default(ajv);
  const validate = ajv.compile(schema);
  assert.equal(validate(config), true, JSON.stringify(validate.errors));
  assert.equal(validate({ ...config, 'versioning-strategy': 'always-bump-patch' }), false);
});

test('the actual Release Please updaters advance every product manifest and both locks together', async t => {
  const directory = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'slopsentral-release-please-')));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const current = Version.parse(JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8')).version);
  const github = await GitHub.create({ owner: 'fixture', repo: 'fixture', defaultBranch: 'main', token: 'unused' });
  const breakingFeature = { sha: 'fixture', message: 'feat!: fixture', type: 'feat', scope: null, breaking: true,
    notes: [], references: [], bareMessage: 'fixture' };
  const next = buildVersioningStrategy({ type: config.versioning, github }).bump(current, [breakingFeature]);
  assert.equal(next.toString(), `${current.major}.${current.minor}.${current.patch + 1}`);
  const options = { version: next, versionsMap: new Map([['.', next]]) };
  /** @type {ExtraFile[]} */
  const extraFiles = config.packages['.']['extra-files'];
  /** @type {[string, { updateContent(content: string): string }][]} */
  const updates = [
    ['package.json', new PackageJson(options)],
    ['package-lock.json', new PackageLockJson(options)],
    ['.release-please-manifest.json', new ReleasePleaseManifest(options)],
    ...extraFiles.map(/** @returns {[string, GenericJson | GenericToml]} */ file => {
      assert.ok(['json', 'toml'].includes(file.type));
      return [file.path, file.type === 'toml' ? new GenericToml(file.jsonpath, next) : new GenericJson(file.jsonpath, next)];
    }),
  ];
  fs.copyFileSync(path.join(root, 'release-please-config.json'), path.join(directory, 'release-please-config.json'));
  for (const [file, updater] of updates) {
    const target = path.join(directory, file);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, updater.updateContent(fs.readFileSync(path.join(root, file), 'utf8')));
  }
  const check = spawnSync('uv', ['run', '--locked', 'python', '-m', 'tools.release_version', 'check', '--root', directory], { cwd: root, encoding: 'utf8' });
  assert.equal(check.status, 0, check.stdout + check.stderr);
  assert.equal(JSON.parse(check.stdout).version, next.toString());
  const lock = fs.readFileSync(path.join(directory, 'uv.lock'));
  const locked = spawnSync('uv', ['lock', '--check', '--offline', '--directory', directory], { encoding: 'utf8' });
  assert.equal(locked.status, 0, locked.stdout + locked.stderr);
  assert.deepEqual(fs.readFileSync(path.join(directory, 'uv.lock')), lock);
});

test('admission holds a version PR for exactly the commits that Release Please puts in the changelog', async () => {
  const messages = [
    'feat(tools): a', 'feature: a', 'fix: a', 'perf: a', 'revert: a', 'fix(a)!: b', 'chore!: a',
    'docs: a\n\nBREAKING CHANGE: b', 'test: a\n\nText.\n\nfix(b): c',
    'docs: a', 'test(evals): a', 'build(xchg): a', 'refactor: a', 'ci: a', 'style: a', 'chore: publish main', 'Add a skill',
    'docs: a\n\nThis fix: none',
  ];
  const options = { owner: 'o', repository: 'r', version: '1.0.1', previousTag: 'a', currentTag: 'b', targetBranch: 'main' };
  /** @type {boolean[]} */
  const expected = [];
  for (const message of messages) {
    const commits = parseConventionalCommits([{ sha: 'a'.repeat(40), message }]);
    const notes = await new DefaultChangelogNotes().buildNotes(commits, options);
    expected.push(notes.split('\n').length > 1);
  }
  assert.deepEqual(new Set(expected), new Set([true, false]));
  const program = 'import json, sys; from tools.release_version import user_facing; print(json.dumps([user_facing(m) for m in json.load(sys.stdin)]))';
  const found = spawnSync('uv', ['run', '--locked', 'python', '-c', program], { cwd: root, encoding: 'utf8', input: JSON.stringify(messages) });
  assert.equal(found.status, 0, found.stderr);
  const held = JSON.parse(found.stdout);
  assert.deepEqual(messages.map((message, index) => [message, held[index]]), messages.map((message, index) => [message, expected[index]]));
});
