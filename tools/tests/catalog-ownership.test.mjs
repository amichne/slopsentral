import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { pathToFileURL } from 'node:url';
import test from 'node:test';
import { auditCatalog, loadCatalog, pluginClosure } from '../catalog.mjs';
import { native, pkl, temporary } from './fixtures/projection-source.mjs';
import { named, required } from './fixtures/required.mjs';

const root = path.resolve(import.meta.dirname, '../..');
// Installed dependencies, such as node_modules, are not source inputs.
/** @param {string} source */
const sourceInput = source => !source.split(path.sep).includes('node_modules');
/**
 * Edits one source JSON file. The value is untyped because a mutation can write an invalid shape.
 * @typedef {(relative: string, transform: (value: any) => void) => void} Edit
 */
/**
 * @param {import("node:test").TestContext} t
 * @param {(edit: Edit, fixture: string) => void} mutate
 * @param {RegExp} [expected]
 */
function checks(t, mutate, expected) {
  const fixture = fs.mkdtempSync(path.join(os.tmpdir(), 'catalog-contract-'));
  t.after(() => fs.rmSync(fixture, { recursive: true, force: true }));
  fs.cpSync(path.join(root, 'source'), path.join(fixture, 'source'), { recursive: true });
  for (const entry of ['tools', 'docs', '.github'])
    fs.cpSync(path.join(root, entry), path.join(fixture, entry), { recursive: true, filter: sourceInput });
  /** @type {Edit} */
  const edit = (relative, transform) => {
    const file = path.join(fixture, relative);
    const value = JSON.parse(fs.readFileSync(file, 'utf8'));
    transform(value);
    fs.writeFileSync(file, JSON.stringify(value));
  };
  mutate(edit, fixture);
  const result = spawnSync(process.execPath, [path.join(root, 'tools/validate-source-graph.mjs'), '--repo', fixture], { encoding: 'utf8' });
  assert.equal(result.status, expected ? 1 : 0, result.stdout + result.stderr);
  if (expected) assert.match(result.stdout + result.stderr, expected);
}
const rejects = checks;

test('accepts reuse of a canonical instruction across plugins', t => {
  checks(t, edit => edit('source/plugins/repository-knowledge/plugin.json', plugin => {
    plugin.instructions.push({ type: 'INSTRUCTION', name: 'kotlin-engineering', path: 'instructions/kotlin-engineering.md', source: { type: 'LOCAL_SOURCE', path: './' } });
  }));
});

test('rejects duplicate identities in the standalone marketplace', t => {
  rejects(t, edit => edit('source/adaptable.marketplace.json', market => {
    market.skills.push(structuredClone(market.skills[0]));
  }), /duplicate marketplace SKILL/i);
});

test('accepts cross-plugin reuse through a hook dependency', t => {
  checks(t, edit => edit('source/hooks/source-graph-valid.hook.json', hook => {
    hook.dependsOn = [{ type: 'SKILL', name: 'manage-json-schemas', path: 'skills/manage-json-schemas', source: { type: 'LOCAL_SOURCE', path: './' } }];
  }));
});

test('rejects a skill that two plugins reference directly', t => {
  rejects(t, edit => edit('source/plugins/kotlin-engineering/plugin.json', plugin => {
    plugin.skills.push({ type: 'SKILL', name: 'directory-design', path: 'skills/directory-design', source: { type: 'LOCAL_SOURCE', path: './' } });
  }), /source\/plugins\/kotlin-engineering\/plugin\.json, source\/plugins\/software-engineering\/plugin\.json: directory-design is referenced by 2 plugins; reference each skill from one plugin/);
});

// The pinned provider tests run the validator archived with older source against this catalog module.
test('only the current validator rejects a shared skill; the catalog that older source projects through accepts it', t => {
  let shared = '';
  rejects(t, (edit, fixture) => {
    shared = fixture;
    edit('source/plugins/kotlin-engineering/plugin.json', plugin => {
      plugin.skills.push({ type: 'SKILL', name: 'directory-design', path: 'skills/directory-design', source: { type: 'LOCAL_SOURCE', path: './' } });
    });
  }, /directory-design is referenced by 2 plugins/);
  const catalog = loadCatalog(shared);
  assert.deepEqual(auditCatalog(catalog), []);
  for (const name of ['kotlin-engineering', 'software-engineering']) {
    const { refs, findings } = pluginClosure(catalog, named(catalog.plugins, name));
    assert.deepEqual(findings, []);
    assert.ok(refs.has('SKILL/directory-design'), name);
  }
});

/** @type {readonly (readonly [string, (manifest: any, skill: object) => void])[]} */
const indirectFields = [
  ['agents', (manifest, skill) => manifest.agents.push(skill)],
  ['hooks', (manifest, skill) => manifest.hooks.push(skill)],
  ['instructions', (manifest, skill) => manifest.instructions.push(skill)],
  ['an inline dependsOn', (manifest, skill) => { manifest.skills[0].dependsOn = [skill]; }],
];
for (const [place, add] of indirectFields) {
  test(`rejects a second plugin that references a skill through ${place}`, t => {
    rejects(t, edit => edit('source/plugins/kotlin-engineering/plugin.json', plugin => {
      add(plugin, { type: 'SKILL', name: 'directory-design', path: 'skills/directory-design', source: { type: 'LOCAL_SOURCE', path: './' } });
    }), /source\/plugins\/kotlin-engineering\/plugin\.json, source\/plugins\/software-engineering\/plugin\.json: directory-design is referenced by 2 plugins; reference each skill from one plugin/);
  });
}

const schemaSkill = { type: 'SKILL', name: 'manage-json-schemas', path: 'skills/manage-json-schemas', source: { type: 'LOCAL_SOURCE', path: './' } };
/** @type {(message: string) => RegExp} */
const exactly = message => new RegExp(`^ERROR ${message.replace(/[.*+?^${}()|[\]\\]/gu, '\\$&')}$`, 'mu');
/** @type {(path: string) => string} */
const carriedBy = path => 'source/plugins/developer-tooling/plugin.json, source/plugins/software-engineering/plugin.json: '
  + 'manage-json-schemas is referenced by 2 plugins; reference each skill from one plugin '
  + `(PLUGIN/developer-tooling -> SKILL/manage-json-schemas; ${path})`;

test('rejects a skill that another skill carries into a second plugin', t => {
  rejects(t, edit => edit('source/adaptable.marketplace.json', market => {
    named(/** @type {{ name: string, dependsOn?: object[] }[]} */ (market.skills), 'mise-project-tooling').dependsOn = [schemaSkill];
  }), exactly(carriedBy('SKILL/mise-project-tooling -> SKILL/manage-json-schemas')));
});

test('rejects a skill that another skill carries below a hook dependency', t => {
  rejects(t, edit => edit('source/hooks/generated-edit-guard.hook.json', hook => {
    hook.dependsOn = [{ type: 'SKILL', name: 'tdd', path: 'skills/tdd', source: { type: 'LOCAL_SOURCE', path: './' }, dependsOn: [schemaSkill] }];
  }), exactly(carriedBy('SKILL/tdd -> SKILL/manage-json-schemas')));
});

test('accepts a hook that carries a skill into a second plugin', t => {
  checks(t, edit => edit('source/hooks/generated-edit-guard.hook.json', hook => { hook.dependsOn = [schemaSkill]; }));
  checks(t, edit => edit('source/adaptable.marketplace.json', market => {
    named(/** @type {{ name: string, dependsOn?: object[] }[]} */ (market.hooks), 'generated-edit-guard').dependsOn = [schemaSkill];
  }));
});

test('accepts canonical agent reuse in a profile', t => {
  checks(t, edit => {
    edit('source/plugins/repository-knowledge/plugin.json', plugin => {
      plugin.agents.push({ type: 'AGENT', name: 'schema-type-enforcer', path: 'agents/schema-type-enforcer.agent.md', source: { type: 'LOCAL_SOURCE', path: './' } });
    });
    edit('source/profiles/agent-authoring-default.json', profile => profile.plugins.push('repository-knowledge'));
  });
});

test('hooks can be reused across alternative bundles', t => {
  checks(t, edit => edit('source/plugins/repository-knowledge/plugin.json', plugin => {
    plugin.hooks.push({ type: 'HOOK', name: 'source-graph-valid', path: 'hooks/source-graph-valid.hook.json', source: { type: 'LOCAL_SOURCE', path: './' } });
  }));
});

test('rejects duplicate hook activation in a profile', t => {
  rejects(t, edit => {
    edit('source/plugins/developer-tooling/plugin.json', plugin => {
      plugin.hooks.push({ type: 'HOOK', name: 'source-graph-valid', path: 'hooks/source-graph-valid.hook.json', source: { type: 'LOCAL_SOURCE', path: './' } });
    });
    edit('source/plugins/repository-knowledge/plugin.json', plugin => {
      plugin.hooks.push({ type: 'HOOK', name: 'source-graph-valid', path: 'hooks/source-graph-valid.hook.json', source: { type: 'LOCAL_SOURCE', path: './' } });
    });
    edit('source/profiles/agent-authoring-default.json', profile => profile.plugins.push('repository-knowledge'));
  }, /agent-authoring-default: selected plugins activate HOOK\/source-graph-valid multiple times/);
});

test('rejects conflicting source locations across bundles', t => {
  rejects(t, edit => edit('source/plugins/developer-tooling/plugin.json', plugin => {
    /** @type {{ skills: { name: string, path: string }[] }} */
    const { skills } = plugin;
    named(skills, 'python-tooling').path = 'skills/semantic-ratchet';
  }), /differs from its canonical marketplace reference/);
});

test('checkout-local planning rejects duplicate hook activation before any host access', t => {
  const fixture = fs.mkdtempSync(path.join(os.tmpdir(), 'profile-composition-'));
  t.after(() => fs.rmSync(fixture, { recursive: true, force: true }));
  fs.cpSync(path.join(root, 'source'), path.join(fixture, 'source'), { recursive: true });
  for (const entry of ['tools', 'docs', '.github'])
    fs.cpSync(path.join(root, entry), path.join(fixture, entry), { recursive: true, filter: sourceInput });
  fs.symlinkSync(path.join(root, 'node_modules'), path.join(fixture, 'node_modules'));
  const file = path.join(fixture, 'source/plugins/developer-tooling/plugin.json');
  const plugin = JSON.parse(fs.readFileSync(file, 'utf8'));
  const marketplace = JSON.parse(fs.readFileSync(path.join(fixture, 'source/adaptable.marketplace.json'), 'utf8'));
  plugin.hooks.push(named(marketplace.hooks, 'generated-edit-guard'));
  fs.writeFileSync(file, JSON.stringify(plugin));
  const codexHome = path.join(fixture, 'unused-home');
  const result = spawnSync(process.execPath, [fs.realpathSync(path.join(fixture, 'tools/profile-lifecycle.mjs')),
    'plan', '--profile', 'agent-authoring-default', '--codex-home', codexHome],
  { encoding: 'utf8', env: { ...process.env, PATH: '' } });
  assert.equal(result.status, 2, result.stdout + result.stderr);
  const output = JSON.parse(result.stdout);
  assert.equal(output.type, 'PROFILE_INVALID_REQUEST');
  assert.match(output.message, /activate HOOK\/generated-edit-guard multiple times/);
  assert.equal(fs.existsSync(codexHome), false);
});

test('rejects payload copies under a composition-only plugin', t => {
  rejects(t, (_edit, fixture) => {
    const file = path.join(fixture, 'source/plugins/repository-knowledge/SKILL.md');
    fs.writeFileSync(file, '# Competing payload\n');
  }, /composition-only/i);
});

test('rejects an unknown chooser role instead of hiding a plugin', t => {
  rejects(t, edit => edit('source/plugins/repository-knowledge/plugin.json', plugin => {
    plugin.metadata.role = 'miscellaneous';
  }), /metadata.role must be default, specialty, or advanced/);
});

test('rejects competing default choices', t => {
  rejects(t, edit => edit('source/plugins/repository-knowledge/plugin.json', plugin => {
    plugin.metadata.role = 'default';
  }), /exactly one default plugin/);
});

test('rejects context delivery without the policy it requests', t => {
  rejects(t, edit => edit('source/hooks/kotlin-engineering-context.hook.json', hook => {
    hook.dependsOn.pop();
  }), /instruction arguments must exactly match canonical instruction dependencies/);
});

test('rejects lifecycle omissions', t => {
  rejects(t, edit => edit('source/hooks/codex/kotlin-engineering-context.hooks.json', adapter => {
    adapter.hooks.SessionStart[0].matcher = '^startup$';
  }), /instruction context must cover the complete SessionStart lifecycle/);
});

for (const [field, value] of Object.entries({ additionalContextLimit: 8192, commandWindows: 'true', matcher: '*' }))
  test(`rejects the unsupported hook handler field ${field}`, t => {
    rejects(t, edit => edit('source/hooks/codex/kotlin-engineering-context.hooks.json', adapter => {
      adapter.hooks.SessionStart[0].hooks[0][field] = value;
    }), new RegExp(`kotlin-engineering-context\\.hooks\\.json: hooks\\.SessionStart\\[0\\]\\.hooks\\[0\\]: unsupported key ${field}\\n`));
  });

const contextMatcher = 'startup|resume|clear|compact|fork';
const otherContextMatchers = ['^(startup|resume|clear|compact)$', '^(startup|resume|clear|compact|fork)$'];
const contextAdapters = ['agent-conduct', 'api-contracts', 'kotlin-engineering']
  .map(name => `source/hooks/codex/${name}-context.hooks.json`);

test('the validator accepts one spelling of the instruction context matcher', t => {
  checks(t, edit => {
    for (const file of contextAdapters) edit(file, adapter => { adapter.hooks.SessionStart[0].matcher = contextMatcher; });
  });
  for (const matcher of otherContextMatchers) for (const file of contextAdapters)
    rejects(t, edit => edit(file, adapter => { adapter.hooks.SessionStart[0].matcher = matcher; }),
      new RegExp(`${path.basename(file, '.hooks.json')}: instruction context must cover the complete SessionStart lifecycle`));
});

// The validator and Pi.pkl each hold the matcher, because Pkl evaluates without access to the validator.
test('the context hooks, the validator, and the Pi projection agree about the matcher', native, t => {
  for (const file of contextAdapters) {
    const adapter = JSON.parse(fs.readFileSync(path.join(root, file), 'utf8'));
    assert.equal(adapter.hooks.SessionStart[0].matcher, contextMatcher, file);
  }
  checks(t, () => {});
  const directory = temporary(t);
  fs.cpSync(path.join(root, 'tools/projection'), directory, { recursive: true });
  /** @param {string} matcher */
  const projectToPi = matcher => {
    const adapter = { hooks: { SessionStart: [{ matcher, hooks: [{ type: 'command', command: 'true' }] }] } };
    const source = { type: 'LOCAL_SOURCE', path: './' };
    const hook = { type: 'HOOK', name: 'fixture', source, path: 'hooks/fixture.hook.json', adapter };
    const reference = { type: 'HOOK', name: 'fixture', sourcePath: 'source/hooks/fixture.hook.json', sha256: `sha256:${'a'.repeat(64)}`, hook };
    const plugin = { name: 'fixture', version: '1.0.0', description: 'Fixture', interface: {}, tags: [], references: [reference] };
    const file = path.join(directory, 'input.json');
    fs.writeFileSync(file, JSON.stringify({ name: 'fixture', owner: { name: 'Fixture' }, description: 'Fixture',
      generatedAt: '2026-10-10T00:00:00Z', sourceSha: 'a'.repeat(40), phase: 'PLAN', projectedDigests: {}, plugins: [plugin] }));
    return spawnSync(required(pkl, 'PKL_BIN'), ['eval', '--no-project', '--no-cache', '--root-dir', directory,
      '--allowed-modules', '^pkl:,^file:', '--allowed-resources', '^prop:,^file:', '-p', 'harness=pi',
      '-p', `input=${pathToFileURL(file).href}`, path.join(directory, 'Project.pkl')], { encoding: 'utf8', timeout: 10000 });
  };
  const accepted = projectToPi(contextMatcher);
  assert.equal(accepted.status, 0, `Pi.pkl must accept ${contextMatcher}: ${accepted.stderr}`);
  for (const matcher of otherContextMatchers) {
    const rejected = projectToPi(matcher);
    assert.notEqual(rejected.status, 0, `Pi.pkl must reject ${matcher}`);
    assert.match(rejected.stderr, /Unsupported Pi hook matcher/);
  }
});

test('field observations preserve a missing route without inventing success', t => {
  const fixture = fs.mkdtempSync(path.join(os.tmpdir(), 'routing-field-contract-'));
  t.after(() => fs.rmSync(fixture, { recursive: true, force: true }));
  fs.cpSync(path.join(root, 'source'), path.join(fixture, 'source'), { recursive: true });
  for (const entry of ['tools', 'docs', '.github'])
    fs.cpSync(path.join(root, entry), path.join(fixture, entry), { recursive: true, filter: sourceInput });
  const file = path.join(fixture, 'source/evals/routing/field-observations.json');
  const payload = JSON.parse(fs.readFileSync(file, 'utf8'));
  payload.observations[0].route = { type: 'NO_PRIMITIVE_ROUTE' };
  payload.observations[0].outcome = 'DRIFT';
  const check = () => {
    fs.writeFileSync(file, JSON.stringify(payload));
    return spawnSync(process.execPath, [path.join(root, 'tools/validate-source-graph.mjs'), '--repo', fixture], { encoding: 'utf8' });
  };
  const drift = check();
  assert.equal(drift.status, 0, drift.stdout + drift.stderr);
  payload.observations[0].outcome = 'PASS';
  const falsePass = check();
  assert.equal(falsePass.status, 1);
  assert.match(falsePass.stdout + falsePass.stderr, /PASS requires the expected primitive route/);
  payload.observations[0].outcome = 'DRIFT';
  payload.observations[0].route.primitive = { type: 'SKILL', name: 'tdd' };
  const invalidRoute = check();
  assert.equal(invalidRoute.status, 1);
  assert.match(invalidRoute.stdout + invalidRoute.stderr, /observation schema/);
});
