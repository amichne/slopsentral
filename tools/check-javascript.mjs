// Type-check every authored JavaScript and TypeScript file. Git lists the files, so a new file
// needs no entry here. Run it with `npm run check:javascript`.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const SOURCE = /\.(?:[cm]?[jt]s|[jt]sx)$/u;
const DECLARATION = /\.d\.(?:[^/]+\.)?[cm]?ts$/u;
const NODE_COMMAND = /^#!.*\bnode\b/u;
// tsc obeys these comments and has no option that turns them off.
const SUPPRESSION = /@ts-(?:ignore|nocheck|expect-error)\b/u;

/**
 * Exact paths, relative to the repository root. A pattern could hide a file that nobody has
 * written yet. `browser` names the program for files that run in a page; every other file is Node.
 * @typedef {{ options: string, browser: string, excluded: readonly string[] }} Layout
 */
/** @type {Layout} */
const layout = {
  options: 'tools/tsconfig.json',
  browser: 'tools/tsconfig.browser.json',
  // tools/prove_build_rules.py checks these: `reject` and `plant` must fail, and the lint
  // configuration needs packages that only its own project installs.
  excluded: [
    'source/skills/structural-prevention/assets/build-rules/typescript/config/eslint.config.mjs',
    'source/skills/structural-prevention/assets/build-rules/typescript/config/no-dropped-outcome.mjs',
    'source/skills/structural-prevention/assets/build-rules/typescript/config/pure.mjs',
    'source/skills/structural-prevention/assets/build-rules/typescript/reject',
    'source/skills/structural-prevention/assets/rule-evals/typescript/eslint.config.mjs',
    'source/skills/structural-prevention/assets/rule-evals/typescript/evals/plant',
  ],
};

/** @typedef {{ options: string, files: string[] }} Program */
/** @typedef {{ type: 'PROGRAMS', programs: Program[] } | { type: 'UNCHECKABLE', reasons: string[] }} Discovery */

/**
 * @param {string} root
 * @param {string[]} args
 * @param {string} [input]
 */
function git(root, args, input = '') {
  const result = spawnSync('git', args, { cwd: root, encoding: 'utf8', input, maxBuffer: 64 * 1024 * 1024 });
  if (result.error || result.status !== 0)
    throw new Error(`git ${args[0]} failed: ${result.error?.message ?? result.stderr.trim()}`);
  return result.stdout.split('\0');
}

/** @param {string} file */
function firstLine(file) {
  const descriptor = fs.openSync(file, 'r');
  try {
    const bytes = Buffer.alloc(256);
    return bytes.toString('utf8', 0, fs.readSync(descriptor, bytes)).split('\n', 1)[0] ?? '';
  } finally {
    fs.closeSync(descriptor);
  }
}

/**
 * The files that a person writes, and a new file before it is staged. A symbolic link has its
 * target as its source, and `.gitattributes` marks each generated file.
 * @param {string} root
 */
function authored(root) {
  const listed = [...new Set(git(root, ['ls-files', '-z', '--cached', '--others', '--exclude-standard']))]
    .filter(file => file && fs.lstatSync(path.join(root, file), { throwIfNoEntry: false })?.isFile())
    .filter(file => SOURCE.test(file) || NODE_COMMAND.test(firstLine(path.join(root, file))))
    .sort();
  const marks = git(root, ['check-attr', '-z', '--stdin', 'linguist-generated'], listed.join('\0'));
  return listed.filter((_file, index) => marks[index * 3 + 2] !== 'set');
}

/**
 * @param {string} root
 * @param {string} config
 */
function configuredFiles(root, config) {
  /** @type {{ files: string[] }} */
  const { files } = JSON.parse(fs.readFileSync(path.join(root, config), 'utf8'));
  return files.map(file => path.posix.join(path.posix.dirname(config), file));
}

/**
 * Give every authored file to one program, or say why the check would not hold.
 * @param {string} root
 * @param {Layout} layout
 * @returns {Discovery}
 */
export function discover(root, { options, browser, excluded }) {
  const files = authored(root);
  const page = configuredFiles(root, browser);
  /** @type {(entry: string) => (file: string) => boolean} */
  const within = entry => file => file === entry || file.startsWith(`${entry}/`);
  const checked = files.filter(file => !excluded.some(entry => within(entry)(file)));
  const node = checked.filter(file => !page.includes(file));
  const reasons = [
    ...(node.length ? [] : ['found no JavaScript file']),
    ...excluded.filter(entry => !files.some(within(entry))).map(entry => `${entry}: excluded, but it names no JavaScript file`),
    ...page.filter(file => !checked.includes(file)).map(file => `${file}: in ${browser}, but it is not an authored file`),
    ...checked.flatMap(file => {
      if (!SOURCE.test(file)) return [`${file}: a Node command needs a JavaScript suffix, because tsc reads no other file`];
      if (DECLARATION.test(file)) return [`${file}: put these types in a module, because tsc does not check a declaration file`];
      return SUPPRESSION.test(fs.readFileSync(path.join(root, file), 'utf8'))
        ? [`${file}: repair the type error, because a suppression comment hides it`] : [];
    }),
  ];
  return reasons.length ? { type: 'UNCHECKABLE', reasons }
    : { type: 'PROGRAMS', programs: [{ options, files: node }, { options: browser, files: page }] };
}

/**
 * Run tsc on exactly these files. A `files` list has no include pattern that can skip one.
 * @param {string} root
 * @param {Program} program
 */
export function typeCheck(root, { options, files }) {
  const { resolve } = createRequire(import.meta.url);
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'check-javascript-'));
  try {
    const config = path.join(directory, 'tsconfig.json');
    fs.writeFileSync(config, JSON.stringify({
      extends: path.resolve(root, options),
      compilerOptions: { typeRoots: [path.resolve(path.dirname(resolve('@types/node/package.json')), '..')] },
      files: files.map(file => path.resolve(root, file)),
    }));
    const compiler = path.join(path.dirname(resolve('typescript/package.json')), 'bin/tsc');
    return spawnSync(process.execPath, [compiler, '--project', config, '--pretty', 'false'],
      { cwd: root, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
}

function main() {
  const root = path.resolve(import.meta.dirname, '..');
  const found = discover(root, layout);
  switch (found.type) {
    case 'UNCHECKABLE':
      for (const reason of found.reasons) console.error(`check-javascript: ${reason}`);
      return 2;
    case 'PROGRAMS':
      return Math.max(...found.programs.map(program => {
        const result = typeCheck(root, program);
        process.stdout.write(result.stdout);
        process.stderr.write(result.error?.message ?? result.stderr);
        console.log(`check-javascript: ${program.options} files=${program.files.length} ${result.status === 0 ? 'passed' : 'failed'}`);
        return result.status ?? 1;
      }));
  }
}

if (process.argv[1] && fs.realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) process.exitCode = main();
