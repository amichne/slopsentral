import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { wave } from '../../source/skills/parallel-tracks/scripts/wave.mjs';
import { pluginPromptNames, pluginSkillNames } from './fixtures/composed-skills.mjs';

const script = fileURLToPath(new URL('../../source/skills/parallel-tracks/scripts/wave.mjs', import.meta.url));
/** @typedef {import('../../source/skills/parallel-tracks/scripts/wave.mjs').Track} Track */
/** @typedef {import('../../source/skills/parallel-tracks/scripts/wave.mjs').Plan} Plan */

/** @type {Track} */
const reader = { id: 'reader', role: 'impact-scout', result: 'Identify the consumer', target: 'v1',
  write: [], resources: [], check: 'Locate the first call' };
const writer = { id: 'writer', role: 'slice-owner', result: 'Update importer', target: 'candidate',
  write: ['src/import', 'test/import'], resources: ['install-A'], check: 'Verify upgrade' };
const plan = { base: 'abc', decision: 'Keep old clients working', reserved: ['schema'], tracks: [reader, writer] };
const source = { id: 'reader', base: plan.base, target: 'v1', changed: [], status: 'passed', evidence: 'client.js load()' };
const checked = { id: 'writer', base: plan.base, target: 'candidate', changed: ['src/import/a.js'],
  status: 'passed', evidence: 'Upgrade from v1 passed' };

test('software engineering owns one orchestration skill and four named roles', () => {
  assert.ok(pluginSkillNames('software-engineering').includes('parallel-tracks'));
  assert.deepEqual(pluginPromptNames('software-engineering'), [
    'slopsentral-delivery-steward', 'slopsentral-impact-scout', 'slopsentral-proof-reviewer', 'slopsentral-slice-owner',
  ]);
});

test('the parent receives one result per ID in plan order with stale or missing evidence open', () => {
  const done = wave(plan, [checked, source]);
  assert.equal(done.open, false);
  assert.match(done.text, /client.js load\(\).*Upgrade from v1 passed/s);
  assert.match(wave(plan, [checked]).text, /Open tracks — "reader"/);
  for (const delta of [{ base: 'older' }, { target: 'preview' },
    ...['failed', 'skipped', 'not run', 'blocked'].map(status => ({ status }))]) {
    assert.equal(wave(plan, [source, { ...checked, ...delta }]).open, true);
  }
  assert.throws(() => wave(plan, [source, source]), /duplicate report/);
  assert.throws(() => wave(plan, [{ ...checked, id: 'old' }]), /Unknown/);
  assert.throws(() => wave(plan, [{ ...source, evidence: '' }]), /Incomplete report/);
});

test('briefs and reports distinguish literal list items from separators and empty labels', () => {
  const write = ['src/a, src/b'];
  const assignment = { ...plan, reserved: ['common, shared'], reservedResources: ['db, cache'],
    tracks: [{ ...reader, id: 'none' }, { ...writer, write, resources: ['one "host", two'] }] };
  const { text, open } = wave(assignment, [{ ...checked, changed: write }]);
  assert.equal(open, true);
  assert.match(text, /Open tracks — "none"$/);
  assert.ok(text.includes('Parent reserves "common, shared"'));
  assert.ok(text.includes('Parent resources — "db, cache"'));
  assert.ok(text.includes('Exclusive resources "one \\"host\\", two"'));
  assert.ok(text.includes('May write "src/a, src/b"'));
  assert.ok(text.includes('Reported changes "src/a, src/b"'));
  const split = wave({ ...plan, tracks: [{ ...writer, write: ['src/a', 'src/b'] }] });
  assert.ok(split.text.includes('May write "src/a", "src/b"'));
  assert.match(wave(plan, [source, checked]).text, /Open tracks — none$/);
});

test('Unicode line separators stay inside their fields', () => {
  const brief = wave({ ...plan, tracks: [{ ...reader, id: 'A\u2028B', result: 'C\u2029D', check: 'E\u0085F' }] });
  assert.doesNotMatch(brief.text, /[\u0085\u2028\u2029]/);
  assert.ok(brief.text.includes('Open tracks — "A\\u2028B"'));
});

test('caseless collisions include final sigma without expanding report grants', () => {
  const assignment = { ...plan, tracks: [{ ...writer, write: ['src/Σ'] }] };
  assert.throws(() => wave({ ...assignment, reserved: ['src/ς/x'] }), /Overlap/);
  assert.throws(() => wave(assignment, [{ ...checked, changed: ['src/ς/x'] }]), /Outside grant/);
  assert.equal(wave(assignment, [{ ...checked, changed: ['src/Σ/x'] }]).open, false);
});

test('reject shared resources, parent paths and overlapping writer grants in either order', () => {
  const sibling = { ...writer, id: 'other', write: ['src/importer'], resources: ['install-B'] };
  /** @param {Track} track */
  const pair = track => wave({ ...plan, tracks: [writer, track] });
  assert.equal(pair(sibling).open, true);
  assert.throws(() => pair({ ...sibling, resources: writer.resources }), /Shared exclusive/);
  for (const file of ['schema/model', 'src', 'src/import', 'src/import/a.js', 'SRC/IMPORT']) {
    assert.throws(() => pair({ ...sibling, write: [file] }), /Overlap/);
    assert.throws(() => wave({ ...plan, tracks: [{ ...sibling, write: [file] }, writer] }), /Overlap/);
  }
  assert.throws(() => wave({ ...plan, reserved: ['caf\u00e9', 'cafe\u0301/x'] }), /Overlap/);
  assert.throws(() => pair(writer), /duplicate track/);
});

test('reserved parent resources stay out of worker hands and appear in the brief', () => {
  assert.throws(() => wave({ ...plan, reservedResources: writer.resources }), /Shared exclusive/);
  assert.throws(() => wave({ ...plan, reservedResources: JSON.parse('"install-B"') }), /reservedResources/);
  const brief = wave({ ...plan, reservedResources: ['install-B'] });
  assert.match(brief.text, /Parent resources .*install-B/);
});

test('readers can overlap but never gain a write grant from a role or a returned path', () => {
  const review = { ...reader, id: 'review', role: 'proof-reviewer' };
  assert.equal(wave({ ...plan, tracks: [reader, review] }).open, true);
  for (const role of [reader, review]) {
    assert.throws(() => wave({ ...plan, tracks: [{ ...role, write: ['a'] }] }), /Invalid write/);
  }
  assert.throws(() => wave(plan, [{ ...source, changed: ['a'] }]), /Outside grant/);
  assert.throws(() => wave({ ...plan, tracks: [{ ...writer, write: [] }] }), /Invalid write/);
});

test('a delivery track holds its branch and never gains a write grant', () => {
  const delivery = { ...reader, id: 'delivery', role: 'delivery-steward', resources: ['branch topic'] };
  const brief = wave({ ...plan, tracks: [writer, delivery] });
  assert.ok(brief.text.includes('## "delivery" / delivery-steward'));
  assert.throws(() => wave({ ...plan, tracks: [{ ...delivery, write: ['a'] }] }), /Invalid write/);
  assert.throws(() => wave({ ...plan, tracks: [delivery, { ...delivery, id: 'second' }] }), /Shared exclusive/);
  assert.throws(() => wave({ ...plan, tracks: [{ ...delivery, role: 'delivery' }] }), /Incomplete brief/);
});

test('literal path boundaries hold for both plans and reports', () => {
  for (const file of ['/tmp/file', '../a', 'src/*', '.git/index', 'src/import/../a', './x', 'a//b']) {
    assert.throws(() => wave({ ...plan, reserved: [file] }), /literal/);
    assert.throws(() => wave(plan, [{ ...checked, changed: [file] }]), /literal/);
  }
  for (const file of ['src/importer/a.js', 'src/Import/a.js', 'schema/model']) {
    assert.throws(() => wave(plan, [{ ...checked, changed: [file] }]), /Outside grant/);
  }
});

// A real repository, exercised with git 2.43.0.
/** @param {import("node:test").TestContext} t */
function repository(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'wave tree é-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const cwd = path.join(root, 'work');
  fs.mkdirSync(cwd);
  /** @param {string[]} args */
  const git = (...args) => {
    const result = spawnSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@example.invalid',
      '-c', 'commit.gpgSign=false', '-c', 'protocol.file.allow=always', ...args], { cwd, encoding: 'utf8' });
    assert.equal(result.status, 0, result.stderr);
    return result.stdout.trim();
  };
  /**
   * @param {string} name
   * @param {string} content
   */
  const write = (name, content) => {
    fs.mkdirSync(path.dirname(path.join(cwd, name)), { recursive: true });
    fs.writeFileSync(path.join(cwd, name), content);
  };
  git('init', '-q', '-b', 'main');
  write('.gitignore', 'ignored/\n');
  for (const name of ['src/import/a.js', 'src/importer/b.js', 'schema/model']) write(name, 'base\n');
  git('add', '-A');
  git('commit', '-q', '-m', 'base');
  const base = git('rev-parse', 'HEAD');
  const observed = { ...plan, base, tracks: [{ ...writer, worktree: cwd }] };
  /** @param {string[]} changed */
  const check = (...changed) => wave(observed, [{ ...checked, base, changed }]);
  return { root, cwd, base, git, write, check, plan: observed };
}

test('a worker that omits a changed path does not pass', t => {
  const { git, write, check } = repository(t);
  assert.equal(check().open, false);
  write('src/import/a.js', 'committed\n');
  git('commit', '-q', '-am', 'work');
  write('src/import/staged é.js', 'x');
  git('add', '-A');
  write('test/import/new file.js', 'x');
  write('ignored/output', 'x');
  const all = ['src/import/a.js', 'src/import/staged é.js', 'test/import/new file.js'];
  const complete = check(...all);
  assert.equal(complete.open, false);
  assert.ok(complete.text.includes('Observed changes in Git ' + all.map(file => JSON.stringify(file)).join(', ')));
  assert.doesNotMatch(complete.text, /not observed/);
  for (const omitted of all) {
    const partial = check(...all.filter(file => file !== omitted));
    assert.equal(partial.open, true);
    assert.ok(partial.text.includes('OPEN — undeclared changes ' + JSON.stringify(omitted) + '\n'));
    assert.match(partial.text, /Open tracks — "writer"$/);
  }
  assert.match(check(...all, 'src/import/b.js').text, /OPEN — declared changes that Git does not show "src\/import\/b.js"/);
});

test('each change outside the grant fails, wherever Git records it', async t => {
  /** @type {Record<string, (tree: ReturnType<typeof repository>) => void>} */
  const cases = {
    unstaged: ({ write }) => write('schema/model', 'x'),
    untracked: ({ write }) => write('src/importer/new', 'x'),
    'staged, then restored': ({ write, git }) => {
      write('schema/model', 'x');
      git('add', '-A');
      write('schema/model', 'base\n');
    },
    'committed, then restored': ({ write, git }) => {
      write('schema/model', 'x');
      git('commit', '-q', '-am', 'x');
      write('schema/model', 'base\n');
    },
    'mode only': ({ cwd }) => fs.chmodSync(path.join(cwd, 'schema/model'), 0o755),
    'renamed out': ({ git }) => git('mv', 'src/import/a.js', 'schema/a.js'),
    'renamed in': ({ git }) => git('mv', 'schema/model', 'src/import/model'),
    symlink: ({ cwd }) => fs.symlinkSync('import', path.join(cwd, 'src/link')),
    'nested repository': ({ root, git }) => git('clone', '-q', path.join(root, 'work'), 'nested'),
  };
  for (const [name, change] of Object.entries(cases)) {
    await t.test(name, t => {
      const tree = repository(t);
      change(tree);
      assert.throws(() => tree.check(), /Outside grant in Git: writer .*\(undeclared\)/);
    });
  }
});

test('a changed submodule is listed by its own path', t => {
  const { cwd, root, git, write } = repository(t);
  git('clone', '-q', '--bare', cwd, path.join(root, 'library'));
  git('submodule', 'add', '-q', path.join(root, 'library'), 'vendor');
  git('commit', '-q', '-am', 'submodule');
  const base = git('rev-parse', 'HEAD');
  /** @param {string[]} grant */
  const check = grant => wave({ ...plan, base, tracks: [{ ...writer, write: grant, worktree: cwd }] },
    [{ ...checked, base, changed: [] }]);
  assert.equal(check(['src']).open, false);
  write('vendor/schema/model', 'x');
  assert.match(check(['vendor']).text, /undeclared changes "vendor"/);
  assert.throws(() => check(['src']), /Outside grant in Git: writer "vendor"/);
});

test('a submodule cannot conceal a change from the observation', t => {
  const { cwd, root, git, write } = repository(t);
  git('clone', '-q', '--bare', cwd, path.join(root, 'library'));
  git('submodule', 'add', '-q', path.join(root, 'library'), 'vendor');
  git('commit', '-q', '-am', 'submodule');
  const base = git('rev-parse', 'HEAD');
  /** @param {string} worktree */
  const check = worktree => wave({ ...plan, base, tracks: [{ ...writer, worktree }] }, [{ ...checked, base, changed: [] }]);
  const linked = path.join(root, 'linked');
  git('worktree', 'add', '-q', linked);
  assert.equal(check(linked).open, false);
  fs.writeFileSync(path.join(linked, 'vendor/hidden.txt'), 'x');
  assert.throws(() => check(linked), /hide paths from Git in .*: "vendor"/);
  git('-C', 'vendor', 'update-index', '--assume-unchanged', 'schema/model');
  write('vendor/schema/model', 'x');
  assert.throws(() => check(cwd), /hide paths from Git in .*: "vendor\/schema\/model"/);
});

test('a worktree that cannot be observed is an error, not a pass', t => {
  const { cwd, root, base, git, plan: observed, check } = repository(t);
  const report = { ...checked, changed: [] };
  /**
   * @param {Partial<Plan>} delta
   * @param {Partial<Track>} track
   */
  const at = (delta, track = {}) => wave({ ...observed, ...delta, tracks: [{ ...writer, worktree: cwd, ...track }] },
    [{ ...report, base: delta.base ?? base }]);
  assert.throws(() => at({ base: 'HEAD' }), /Base is not a commit ID/);
  assert.throws(() => at({ base: '0'.repeat(40) }), /Base is not a commit ID/);
  assert.equal(at({ base: base.slice(0, 12) }).open, false);
  assert.throws(() => at({}, { worktree: 'work' }), /absolute worktree/);
  assert.throws(() => at({}, { worktree: path.join(cwd, 'src') }), /Not the top of a worktree/);
  assert.throws(() => at({}, { worktree: path.join(root, 'absent') }), /Missing worktree/);
  assert.throws(() => at({}, { worktree: root }), /git rev-parse failed/);
  const other = { ...writer, id: 'other', write: ['docs'], resources: [], worktree: cwd };
  assert.throws(() => wave({ ...observed, tracks: [...observed.tracks, other] }), /Shared worktree/);
  for (const flag of ['assume-unchanged', 'skip-worktree']) {
    git('update-index', '--' + flag, 'schema/model');
    assert.throws(() => check(), /Index flags .* hide paths .*"schema\/model"/);
    git('update-index', '--no-' + flag, 'schema/model');
  }
  git('commit', '-q', '--amend', '-m', 'rewritten');
  assert.match(check().text, /OPEN — worktree HEAD does not descend from the base/);
  assert.equal(check().open, true);
  git('switch', '-q', '--orphan', 'empty');
  assert.throws(() => check(), /Unborn HEAD/);
});

test('a track without a worktree states that its change list was only declared', () => {
  const { text, open } = wave(plan, [source, checked]);
  assert.equal(open, false);
  assert.equal(text.match(/Change list declared by the worker, not observed in Git/g)?.length, 2);
});

test('observation leaves the index unchanged and ignores the Git variables of a hook', t => {
  const { cwd, root, base, plan: observed } = repository(t);
  fs.utimesSync(path.join(cwd, 'schema/model'), 1, 1);
  const index = path.join(cwd, '.git/index');
  const before = fs.readFileSync(index);
  const inputs = { 'plan.json': observed, 'report.json': { ...checked, base, changed: [] } };
  for (const [name, value] of Object.entries(inputs)) fs.writeFileSync(path.join(root, name), JSON.stringify(value));
  const run = () => spawnSync(process.execPath, [script, ...Object.keys(inputs)],
    { cwd: root, encoding: 'utf8', env: { ...process.env, GIT_DIR: '/nonexistent', GIT_INDEX_FILE: '/nonexistent' } });
  const clean = run();
  assert.equal(clean.status, 0, clean.stderr);
  assert.ok(fs.readFileSync(index).equals(before), 'the observation wrote the index');
  fs.writeFileSync(path.join(cwd, 'src/import/a.js'), 'x');
  assert.equal(run().status, 1);
  fs.writeFileSync(path.join(cwd, 'schema/model'), 'x');
  const outside = run();
  assert.equal(outside.status, 2);
  assert.match(outside.stderr, /Outside grant in Git: writer "schema\/model" \(undeclared\)/);
});

test('command distinguishes planning, open reports, complete reports and invalid inputs', t => {
  const cwd = fs.mkdtempSync(path.join(os.tmpdir(), 'wave-'));
  t.after(() => fs.rmSync(cwd, { recursive: true, force: true }));
  /** @param {object[]} inputs */
  function run(...inputs) {
    const args = inputs.map((input, i) => {
      const name = 'input-' + i + '.json';
      fs.writeFileSync(path.join(cwd, name), JSON.stringify(input));
      return name;
    });
    return spawnSync(process.execPath, [script, ...args], { cwd, encoding: 'utf8' });
  }
  assert.equal(run(plan).status, 0);
  assert.equal(run(plan, source).status, 1);
  assert.equal(run(plan, source, checked).status, 0);
  assert.equal(run(plan, source, source).status, 2);
});

test('a parent can import the checker from stdin without starting the CLI', () => {
  const result = spawnSync(process.execPath, ['--input-type=module', '-'], {
    input: "import { wave } from './source/skills/parallel-tracks/scripts/wave.mjs';",
    cwd: path.resolve(import.meta.dirname, '../..'),
    encoding: 'utf8',
  });
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout, '');
});
