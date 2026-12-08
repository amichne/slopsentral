import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { decode, runHook } from '../../source/hooks/pi/adapter.ts';

test('hook responses keep context, rejection, and malformed results distinct', () => {
  assert.deepEqual(decode('{}'), { type: 'accepted', context: '' });
  assert.deepEqual(decode('{"hookSpecificOutput":{"additionalContext":"policy"}}'), { type: 'accepted', context: 'policy' });
  assert.deepEqual(decode('{"decision":"block","reason":"review needed"}'), { type: 'blocked', reason: 'review needed' });
  for (const input of ['', '[]', '{"decision":"allow"}', '{"unexpected":true}', '{"hookSpecificOutput":{}}']) assert.equal(decode(input).type, 'failed');
});

test('real hook subprocess preserves literal roots, stdin and cwd, with bounded failures', async t => {
  const directory = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "Pi adapter 'literal; $root ")));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  fs.mkdirSync(path.join(directory, 'hooks'));
  const script = path.join(directory, 'hooks/fixture.mjs');
  const hook = { name: 'fixture', event: 'Stop', command: 'node hooks/fixture.mjs', timeout: 2 };
  fs.writeFileSync(script, `let text = ''; for await (const chunk of process.stdin) text += chunk; const input = JSON.parse(text); console.log(JSON.stringify({hookSpecificOutput:{additionalContext:[input.hook_event_name,input.session_id,process.cwd(),process.env.PLUGIN_ROOT].join('|')}}));`);
  assert.deepEqual(await runHook(hook, directory, directory, "session ' $literal"), { type: 'accepted', context: `Stop|session ' $literal|${directory}|${directory}` });
  fs.writeFileSync(script, 'console.log("not JSON")');
  assert.deepEqual(await runHook(hook, directory, directory, 'session'), { type: 'failed', reason: 'HOOK_INVALID_JSON' });
  fs.writeFileSync(script, 'process.exit(3)');
  assert.match((await runHook(hook, directory, directory, 'session')).reason, /HOOK_EXIT_3/);
  fs.writeFileSync(script, 'setInterval(() => {}, 1000)');
  assert.deepEqual(await runHook({ ...hook, timeout: 0.05 }, directory, directory, 'session'), { type: 'failed', reason: 'HOOK_TIMEOUT' });
  const controller = new AbortController();
  const pending = runHook(hook, directory, directory, 'session', controller.signal);
  controller.abort();
  assert.deepEqual(await pending, { type: 'failed', reason: 'HOOK_CANCELLED' });
  fs.writeFileSync(script, 'process.stdout.write("x".repeat(1024 * 1024 + 1))');
  assert.deepEqual(await runHook(hook, directory, directory, 'session'), { type: 'failed', reason: 'HOOK_OUTPUT_LIMIT' });
});

test('hook responses carry a PreToolUse deny as a rejection and reject other permission decisions', () => {
  const deny = { hookEventName: 'PreToolUse', permissionDecision: 'deny', permissionDecisionReason: 'load a skill' };
  assert.deepEqual(decode(JSON.stringify({ hookSpecificOutput: deny })), { type: 'blocked', reason: 'load a skill' });
  for (const output of [{ ...deny, permissionDecision: 'ask' }, { ...deny, permissionDecisionReason: ' ' },
    { ...deny, hookEventName: 'Stop' }, { ...deny, updatedInput: {} }])
    assert.deepEqual(decode(JSON.stringify({ hookSpecificOutput: output })), { type: 'failed', reason: 'HOOK_INVALID_DECISION' });
});

test('the canonical work-loop hook gates a Pi edit, then adds its phase card, with state in the plugin data directory', async t => {
  const directory = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "Pi work loop 'literal; $root ")));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  fs.mkdirSync(path.join(directory, 'hooks'));
  fs.copyFileSync(new URL('../../source/hooks/work-loop.py', import.meta.url), path.join(directory, 'hooks/work-loop.py'));
  const data = path.join(directory, 'data');
  // A parent host's data directory, such as Copilot's, must not receive Pi's loop state.
  const previous = process.env.COPILOT_PLUGIN_DATA;
  process.env.COPILOT_PLUGIN_DATA = path.join(directory, 'other host');
  t.after(() => { if (previous === undefined) delete process.env.COPILOT_PLUGIN_DATA; else process.env.COPILOT_PLUGIN_DATA = previous; });
  const hook = event => ({ name: 'work-loop', event, command: 'python3 -I -B hooks/work-loop.py', timeout: 10, activation: 'automatic' });
  const edit = { name: 'Edit', input: { path: 'src/Order.kt', oldText: 'a', newText: 'b' } };
  assert.deepEqual(await runHook(hook('UserPromptSubmit'), directory, directory, 'session', undefined, [], { data }), { type: 'accepted', context: '' });
  const denied = await runHook(hook('PreToolUse'), directory, directory, 'session', undefined, [], { data, tool: edit });
  assert.equal(denied.type, 'blocked');
  assert.match(denied.reason, /`kotlin-design-practices`/);
  const retried = await runHook(hook('PreToolUse'), directory, directory, 'session', undefined, [], { data, tool: edit });
  assert.equal(retried.type, 'accepted');
  assert.match(retried.context, /Now Change/);
  assert.equal(JSON.parse(fs.readFileSync(path.join(data, 'work-loop/session.json'), 'utf8')).position, 'CHANGE');
  assert.equal(fs.existsSync(path.join(directory, 'other host')), false);
});
