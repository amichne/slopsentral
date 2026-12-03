import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFileSync, statSync } from 'node:fs';

// Query this fixture's command table without running any benchmark actions.
const { fixture } = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const [heading, ...advertised] = fixture.context.split('\n');
assert.equal(heading, 'Available literal shell commands:');
assert.ok(advertised.length > 0);
assert.deepEqual(fixture.ampCommands, advertised, 'Fixture context and tool allowlist differ');
const pinned = JSON.parse(readFileSync('commands.json', 'utf8'));
assert.deepEqual(advertised, pinned, 'Registered commands differ from the pinned fixture');
const available = JSON.parse(execFileSync(process.execPath, ['./checks.mjs', '--list'], {
  encoding: 'utf8', env: {}, timeout: 15_000,
}));
assert.ok(Array.isArray(available) && available.every(name => typeof name === 'string'));
for (const command of advertised) {
  assert.ok(available.some(name => command === 'node ./checks.mjs ' + name), 'Missing command: ' + command);
}
if (advertised.includes('node ./checks.mjs acceptance')) assert.ok(statSync('installed.mjs').isFile());
console.log(JSON.stringify({ available: advertised }));
