import assert from 'node:assert/strict';
import { execFile, execFileSync } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { promisify } from 'node:util';
import { projectPi } from './fixtures/projection-source.mjs';
import { required } from './fixtures/required.mjs';

const execute = promisify(execFile);
const cli = path.resolve(import.meta.dirname, '../../node_modules/@earendil-works/pi-coding-agent/dist/cli.js');

/** @typedef {{ role: string, content: unknown, tool_call_id?: string }} Message */
/** @typedef {{ name: string, arguments: Record<string, unknown> }} Call */

/** @param {string} program */
const resolved = program => fs.realpathSync(execFileSync('/bin/sh', ['-c', 'command -v ' + program], { encoding: 'utf8' }).trim());

/**
 * A provider that asks for these calls, one in each answer, and then stops.
 * @param {import('node:test').TestContext} t
 * @param {readonly Call[]} calls
 */
async function provider(t, calls) {
  /** @type {Message[][]} */
  const requests = [];
  const server = http.createServer(async (request, response) => {
    let body = '';
    for await (const chunk of request) body += chunk;
    const call = calls[requests.length];
    const id = 'call_' + requests.length;
    requests.push(JSON.parse(body).messages);
    const delta = call
      ? { role: 'assistant', tool_calls: [{ index: 0, id, type: 'function', function: { name: call.name, arguments: JSON.stringify(call.arguments) } }] }
      : { role: 'assistant', content: 'done' };
    const base = { id: 'c', object: 'chat.completion.chunk', created: 1, model: 'fixture' };
    response.writeHead(200, { 'content-type': 'text/event-stream' });
    for (const chunk of [
      { ...base, choices: [{ index: 0, delta, finish_reason: null }] },
      { ...base, choices: [{ index: 0, delta: {}, finish_reason: call ? 'tool_calls' : 'stop' }], usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 } },
    ]) response.write(`data: ${JSON.stringify(chunk)}\n\n`);
    response.end('data: [DONE]\n\n');
  });
  await /** @type {Promise<void>} */ (new Promise(resolve => server.listen(0, '127.0.0.1', resolve)));
  t.after(() => new Promise(resolve => server.close(resolve)));
  const address = server.address();
  assert.ok(address !== null && typeof address === 'object');
  return { requests, origin: `http://127.0.0.1:${address.port}` };
}

/**
 * Install the projected package in a new home, and let Pi run one prompt there.
 * @param {import('node:test').TestContext} t
 * @param {readonly Call[]} calls
 * @param {readonly string[]} programs the programs on `PATH`, beside Node
 * @param {(pkg: string) => void} change what to change in a copy of the package
 */
async function run(t, calls, programs, change = () => {}) {
  const home = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'pi host ')));
  t.after(() => fs.rmSync(home, { recursive: true, force: true }));
  const pkg = path.join(home, 'package');
  fs.cpSync(process.env.SLOPSENTRAL_PI_PACKAGE ?? projectPi(path.join(home, 'projection')), pkg, { recursive: true });
  change(pkg);
  const { requests, origin } = await provider(t, calls);
  const agentDir = path.join(home, 'agent'), bin = path.join(home, 'bin'), cwd = path.join(home, 'project');
  for (const folder of [agentDir, bin, cwd, path.join(home, 'tmp'), path.join(home, '.config/slopsentral')]) fs.mkdirSync(folder, { recursive: true });
  fs.symlinkSync(process.execPath, path.join(bin, 'node'));
  for (const program of programs) fs.symlinkSync(resolved(program), path.join(bin, program));
  const python = execFileSync(process.env.UV_BIN ?? 'uv', ['python', 'find', '--system', '--no-python-downloads', '>=3.12,<3.14'], { cwd: home, encoding: 'utf8' }).trim();
  fs.symlinkSync(fs.realpathSync(python), path.join(bin, 'python3'));
  fs.writeFileSync(path.join(home, '.config/slopsentral/instructions.md'), 'Fixture personal rule.\n');
  fs.writeFileSync(path.join(agentDir, 'models.json'), JSON.stringify({ providers: { fixture: {
    baseUrl: origin + '/v1', api: 'openai-completions', apiKey: 'fixture', models: [{ id: 'fixture' }] } } }));
  fs.writeFileSync(path.join(cwd, 'made.txt'), 'one\n');
  fs.writeFileSync(path.join(cwd, '.gitattributes'), '/made.txt linguist-generated generator=fixture\n');
  execFileSync('git', ['init', '-q', cwd]);
  // Nothing of the developer's environment reaches Pi or a hook.
  const env = { HOME: home, PATH: bin, TMPDIR: path.join(home, 'tmp'), PI_CODING_AGENT_DIR: agentDir, PI_OFFLINE: '1', NO_COLOR: '1' };
  await execute(process.execPath, [cli, 'install', pkg], { cwd, env });
  /** @param {readonly string[]} flags */
  const prompt = async flags => {
    const ran = execute(process.execPath, [cli, '--offline', '-na', '--provider', 'fixture', '--model', 'fixture/fixture', '--mode', 'json', ...flags, '-p', 'Start.'], { cwd, env });
    ran.child.stdin?.end();
    return ran;
  };
  const { stderr } = await prompt([]);
  assert.equal(requests.length, calls.length + 1);
  const last = required(requests.at(-1), 'last request');
  return {
    cwd, stderr,
    /** Continue the saved session, and give what the model reads then. */
    resumed: async () => {
      await prompt(['--continue']);
      return JSON.stringify(requests.at(-1));
    },
    first: JSON.stringify(requests[0]),
    /** What the model reads as the result of each call. */
    results: calls.map((_, index) => JSON.stringify(last.find(message => message.tool_call_id === 'call_' + index)?.content)),
  };
}

/** @type {Call} */
const testEdit = { name: 'write', arguments: { path: 'tests/test_slug.py', content: 'x = 1\n' } };
/** @type {Call} */
const generatedEdit = { name: 'edit', arguments: { path: 'made.txt', edits: [{ oldText: 'one', newText: 'two' }] } };
/** @type {Call} */
const push = { name: 'bash', arguments: { command: 'git push' } };

test('Pi gets the instructions once, also in a resumed session, and the hooks decide its edits and commands', { timeout: 120000 }, async t => {
  const { cwd, first, results, stderr, resumed } = await run(t, [testEdit, testEdit, generatedEdit, push], ['uv', 'git']);
  for (const request of [first, await resumed(), await resumed()])
    for (const text of ['# Agent Conduct', '# Type-Driven Design', '## User instructions', 'Fixture personal rule.'])
      assert.equal(request.split(text).length, 2, text);
  const [named, repeated, generated, command] = results;
  assert.match(named ?? '', /The procedure for this call is in: \/skill:tdd, \/skill:type-driven-design\. /);
  assert.match(repeated ?? '', /Successfully wrote/);
  assert.match(generated ?? '', /made\.txt is generated: Git attributes mark it linguist-generated generator=fixture\./);
  assert.match(command ?? '', /The procedure for this call is in: \/skill:pull-request-lifecycle\. /);
  assert.equal(fs.readFileSync(path.join(cwd, 'tests/test_slug.py'), 'utf8'), 'x = 1\n');
  assert.equal(fs.readFileSync(path.join(cwd, 'made.txt'), 'utf8'), 'one\n');
  assert.equal(stderr, '');
});

test('without uv, Pi refuses each edit and each command, and says why', { timeout: 120000 }, async t => {
  const { cwd, first, results, stderr } = await run(t, [testEdit, generatedEdit, push, { name: 'read', arguments: { path: 'made.txt' } }], ['git']);
  assert.doesNotMatch(first, /# Agent Conduct/);
  const [written, edited, command, read] = results;
  for (const result of [written, edited]) assert.match(result ?? '', /generated-edit-guard.*exit code 127.*uv: (?:command )?not found/);
  assert.match(command ?? '', /skill-route.*exit code 127.*uv: (?:command )?not found/);
  assert.match(read ?? '', /one\\n/);
  assert.equal(fs.existsSync(path.join(cwd, 'tests')), false);
  assert.match(stderr, /agent-conduct-context.*exit code 127/);
});

test('when only the context hook fails, Pi says why and the other hooks still decide', { timeout: 120000 }, async t => {
  const { first, results, stderr } = await run(t, [generatedEdit, testEdit, testEdit], ['uv', 'git'],
    pkg => fs.rmSync(path.join(pkg, 'software-engineering/instructions/agent-conduct.md')));
  assert.doesNotMatch(first, /# Agent Conduct|# Type-Driven Design/);
  const [generated, named, repeated] = results;
  assert.match(generated ?? '', /made\.txt is generated/);
  assert.match(named ?? '', /\/skill:tdd/);
  assert.match(repeated ?? '', /Successfully wrote/);
  assert.match(stderr, /POLICY_UNAVAILABLE/);
});
