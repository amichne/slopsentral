import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import test from 'node:test';
import { judge, rejections, trackedPaths } from '../harness-context-files.mjs';

/** @import { Host } from '../harness-context-files.mjs' */

const root = path.resolve(import.meta.dirname, '../..');
const command = path.join(root, 'tools/harness-context-files.mjs');

/** @type {Record<Host, readonly (readonly [file: string, name: string])[]>} */
const rejected = {
  CLAUDE_CODE: [
    ['CLAUDE.md', 'CLAUDE.md'],
    ['source/skills/tdd/CLAUDE.md', 'CLAUDE.md'],
    ['.claude/CLAUDE.md', 'CLAUDE.md'],
    ['.agents/plugins/software-engineering/CLAUDE.md', 'CLAUDE.md'],
    ['docs/claude.md', 'CLAUDE.md'],
    ['CLAUDE.local.md', 'CLAUDE.local.md'],
    ['tools/.claude.md', '.claude.md'],
    ['tools/.claude.local.md', '.claude.local.md'],
    ['.claude/rules/testing.md', '.claude/rules/**/*.md'],
    ['tools/.claude/rules/python/style.md', '.claude/rules/**/*.md'],
  ],
  GEMINI_CLI: [['GEMINI.md', 'GEMINI.md'], ['docs/Gemini.md', 'GEMINI.md']],
  GITHUB_COPILOT: [
    ['.github/copilot-instructions.md', '.github/copilot-instructions.md'],
    ['.github/instructions/python.instructions.md', '.github/instructions/**/*.instructions.md'],
    ['.github/instructions/tools/python.instructions.md', '.github/instructions/**/*.instructions.md'],
  ],
  CURSOR: [
    ['.cursorrules', '.cursorrules'],
    ['tools/.cursorrules', '.cursorrules'],
    ['.cursor/rules/style.mdc', '.cursor/rules/**/*'],
    ['tools/.cursor/rules/python/style.mdc', '.cursor/rules/**/*'],
  ],
  WINDSURF: [
    ['.windsurfrules', '.windsurfrules'],
    ['tools/.windsurfrules', '.windsurfrules'],
    ['.windsurf/rules/style.md', '.windsurf/rules/**/*'],
  ],
  CLINE: [
    ['.clinerules', '.clinerules'],
    ['tools/.clinerules', '.clinerules'],
    ['.clinerules/style.md', '.clinerules/*'],
  ],
};

for (const [host, files] of Object.entries(rejected)) {
  test(`a context file that only ${host} reads is rejected with its host and name`, () => {
    for (const [file, name] of files) assert.deepEqual(judge(file), { type: 'HARNESS_CONTEXT_FILE', path: file, host, name });
  });
}

test('the shared convention, host settings, and look-alike names are permitted', () => {
  for (const file of [
    'AGENTS.md', 'AGENT.md', 'source/concepts/AGENTS.md', 'AGENTS.claims',
    '.claude-plugin/plugin.json', '.claude-plugin/marketplace.json', '.claude/settings.json', '.claude/agents/reviewer.md',
    '.cursor/mcp.json', '.windsurf/workflows/release.md', '.clinerules/workflows/release.md',
    '.github/plugin/software-engineering/agents/slice-owner.agent.md', '.github/instructions/README.md',
    'docs/claude-code.md', 'docs/NOT-CLAUDE.md', 'docs/CLAUDE.mdx', 'docs/CLAUDE.md.tmpl', 'docs/CLAUDExmd', 'CLAUDE.md/notes.txt',
    'docs/copilot-instructions.md', 'docs/python.instructions.md', 'docs/.github/copilot-instructions.md',
  ]) assert.deepEqual(judge(file), { type: 'PERMITTED' }, file);
});

test('every rejected path is reported, and no permitted path is', () => {
  assert.deepEqual(rejections(['AGENTS.md', 'GEMINI.md', 'README.md', 'CLAUDE.md']).map(({ path: file }) => file), ['GEMINI.md', 'CLAUDE.md']);
});

/** @param {import('node:test').TestContext} t */
function repository(t) {
  const directory = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'harness-context-files-')));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const env = Object.fromEntries(Object.entries(process.env)
    .filter(([key]) => !key.startsWith('GIT_') && key !== 'BASH_ENV' && key !== 'ENV'));
  /** @param {string[]} args */
  const git = (...args) => execFileSync('git', args, { cwd: directory, env });
  /**
   * @param {string} file
   * @param {string} text
   */
  const write = (file, text) => {
    fs.mkdirSync(path.dirname(path.join(directory, file)), { recursive: true });
    fs.writeFileSync(path.join(directory, file), text);
  };
  git('init', '-q', '--initial-branch=main');
  write('AGENTS.md', 'Claude Code reads CLAUDE.md, and Gemini CLI reads GEMINI.md.\n');
  git('add', 'AGENTS.md');
  return { directory, env, git, write };
}

test('this repository tracks no harness context file', () => {
  const listed = trackedPaths(root);
  assert.equal(listed.type, 'TRACKED');
  assert.ok(listed.paths.includes('AGENTS.md'));
  assert.deepEqual(rejections(listed.paths), []);
  const result = spawnSync(process.execPath, [command], { cwd: root, encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr);
});

test('the command reads the tracked names of the whole repository', t => {
  const { directory, env, git, write } = repository(t);
  const check = (cwd = directory) => spawnSync(process.execPath, [command], { cwd, env, encoding: 'utf8' });
  write('docs/näme\n/CLAUDE.md', '@AGENTS.md\n');
  write('tools/run.mjs', '');
  assert.equal(check().status, 0, 'an untracked file is a local file, which the rule permits');
  git('add', '.');
  for (const cwd of [directory, path.join(directory, 'tools')]) {
    const result = check(cwd);
    assert.equal(result.status, 1);
    assert.equal(result.stderr, 'HARNESS_CONTEXT_FILE: "docs/näme\\n/CLAUDE.md" is a context file (CLAUDE.md) of Claude Code; '
      + 'put the content in the nearest AGENTS.md or a guide that it routes to.\n');
  }
});

test('a directory without Git stops the command', t => {
  const { directory, env } = repository(t);
  fs.rmSync(path.join(directory, '.git'), { recursive: true });
  const result = spawnSync(process.execPath, [command], { cwd: directory, env, encoding: 'utf8' });
  assert.equal(result.status, 2);
  assert.match(result.stderr, /^TRACKED_PATHS_UNAVAILABLE: .*not a git repository/u);
});

test('the source check rejects a staged harness context file', t => {
  const { directory, env, git, write } = repository(t);
  git('-c', 'user.name=Gate Test', '-c', 'user.email=gate@example.invalid', 'commit', '-qm', 'test: base');
  git('update-ref', 'refs/remotes/origin/main', 'HEAD');
  // Isolate this rule; the source and catalog validators have their own checks.
  write('.git/bin/node', `#!${process.execPath}
const [script, ...args] = process.argv.slice(2);
if (script !== 'tools/harness-context-files.mjs') process.exit(0);
const { spawnSync } = require('node:child_process');
process.exit(spawnSync(process.execPath, [${JSON.stringify(command)}, ...args], { stdio: 'inherit' }).status ?? 1);
`);
  fs.chmodSync(path.join(directory, '.git/bin/node'), 0o755);
  /** @type {{ scripts: Record<string, string> }} */
  const { scripts } = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'));
  const check = () => spawnSync('bash', ['--noprofile', '--norc', '-c', scripts['check:source'] ?? 'exit 1'], {
    cwd: directory, env: { ...env, PATH: `${directory}/.git/bin:${process.env.PATH}` }, encoding: 'utf8',
  });
  const clean = check();
  assert.equal(clean.status, 0, clean.stderr);
  write('CLAUDE.md', '@AGENTS.md\n');
  git('add', 'CLAUDE.md');
  const result = check();
  assert.equal(result.status, 1);
  assert.match(result.stderr, /^HARNESS_CONTEXT_FILE: "CLAUDE\.md" /u);
});
