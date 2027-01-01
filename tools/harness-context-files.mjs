// Reject a tracked file whose name makes it the context file of one agent host. Agent context is in
// AGENTS.md files and the guides that they route to, so that every host reads the same text.
// This check needs the Git index. `validate-source-graph.mjs` also judges frozen copies, which have none.
import fs from 'node:fs';
import process from 'node:process';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

/** @typedef {'CLAUDE_CODE' | 'GEMINI_CLI' | 'GITHUB_COPILOT' | 'CURSOR' | 'WINDSURF' | 'CLINE'} Host */
/**
 * Path globs: `*` stays in one directory, and `**` with a slash is any number of directories.
 * @typedef {{ title: string, anyDirectory: readonly string[], repositoryRoot: readonly string[] }} ContextFiles
 */
/** @typedef {{ type: 'HARNESS_CONTEXT_FILE', path: string, host: Host, name: string }} Rejection */
/** @typedef {{ type: 'PERMITTED' } | Rejection} Verdict */
/** @typedef {{ type: 'TRACKED', paths: string[] } | { type: 'TRACKED_PATHS_UNAVAILABLE', reason: string }} Listing */

/** @type {Record<Host, ContextFiles>} */
const contextFiles = {
  CLAUDE_CODE: {
    title: 'Claude Code',
    anyDirectory: ['CLAUDE.md', 'CLAUDE.local.md', '.claude.md', '.claude.local.md', '.claude/rules/**/*.md'],
    repositoryRoot: [],
  },
  GEMINI_CLI: { title: 'Gemini CLI', anyDirectory: ['GEMINI.md'], repositoryRoot: [] },
  GITHUB_COPILOT: {
    title: 'GitHub Copilot',
    anyDirectory: [],
    repositoryRoot: ['.github/copilot-instructions.md', '.github/instructions/**/*.instructions.md'],
  },
  CURSOR: { title: 'Cursor', anyDirectory: ['.cursorrules', '.cursor/rules/**/*'], repositoryRoot: [] },
  WINDSURF: { title: 'Windsurf', anyDirectory: ['.windsurfrules', '.windsurf/rules/**/*'], repositoryRoot: [] },
  CLINE: { title: 'Cline', anyDirectory: ['.clinerules', '.clinerules/*'], repositoryRoot: [] },
};

/**
 * Case does not count: on a file system that ignores case, a host that opens `CLAUDE.md` gets `claude.md`.
 * @param {string} glob
 */
function pattern(glob) {
  const source = glob.replace(/\*\*\/|\*|[.]/gu, token =>
    token === '**/' ? '(?:[^/]+/)*' : token === '*' ? '[^/]+' : '\\.');
  return new RegExp(`^${source}$`, 'iu');
}

const rules = /** @type {Host[]} */ (Object.keys(contextFiles)).flatMap(host => {
  const { anyDirectory, repositoryRoot } = contextFiles[host];
  return [
    ...anyDirectory.map(name => ({ host, name, matches: pattern(`**/${name}`) })),
    ...repositoryRoot.map(name => ({ host, name, matches: pattern(name) })),
  ];
});

/**
 * @param {string} path relative to the repository root, with `/` separators
 * @returns {Verdict}
 */
export function judge(path) {
  const rule = rules.find(({ matches }) => matches.test(path));
  return rule ? { type: 'HARNESS_CONTEXT_FILE', path, host: rule.host, name: rule.name } : { type: 'PERMITTED' };
}

/**
 * @param {readonly string[]} paths
 * @returns {Rejection[]}
 */
export function rejections(paths) {
  return paths.map(judge).filter(verdict => verdict.type === 'HARNESS_CONTEXT_FILE');
}

/**
 * The index of the repository that holds `directory`, so a staged file counts before its commit.
 * @param {string} directory
 * @returns {Listing}
 */
export function trackedPaths(directory) {
  const result = spawnSync('git', ['ls-files', '-z', '--full-name', '--', ':/'],
    { cwd: directory, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
  if (result.error || result.status !== 0)
    return { type: 'TRACKED_PATHS_UNAVAILABLE', reason: result.error?.message ?? result.stderr.trim() };
  return { type: 'TRACKED', paths: result.stdout.split('\0').filter(Boolean) };
}

function main() {
  const listing = trackedPaths(process.cwd());
  switch (listing.type) {
    case 'TRACKED_PATHS_UNAVAILABLE':
      console.error(`${listing.type}: ${listing.reason}`);
      return 2;
    case 'TRACKED': {
      const rejected = rejections(listing.paths);
      for (const { type, path, host, name } of rejected)
        console.error(`${type}: ${JSON.stringify(path)} is a context file (${name}) of ${contextFiles[host].title}; `
          + 'put the content in the nearest AGENTS.md or a guide that it routes to.');
      if (rejected.length > 0) return 1;
      console.log('OK no harness context file is tracked');
      return 0;
    }
  }
}

if (process.argv[1] && fs.realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) process.exitCode = main();
