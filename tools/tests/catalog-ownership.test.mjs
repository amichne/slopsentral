import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { auditCatalog, loadCatalog, pluginClosure } from '../catalog.mjs';
import { named } from './fixtures/required.mjs';

const root = path.resolve(import.meta.dirname, '../..');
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

/** @type {readonly (readonly [string, string, (manifest: any) => void])[]} */
const unstated = [
  ['no homepage', 'homepage must be text', manifest => { delete manifest.homepage; }],
  ['a null homepage', 'homepage must be text', manifest => { manifest.homepage = null; }],
  ['an empty homepage', 'homepage must be text', manifest => { manifest.homepage = ''; }],
  ['no presentation', 'presentation must be an object', manifest => { delete manifest.presentation; }],
  ['a null presentation', 'presentation must be an object', manifest => { manifest.presentation = null; }],
  ['a list as presentation', 'presentation must be an object', manifest => { manifest.presentation = []; }],
];
for (const [state, message, change] of unstated) {
  test(`rejects a plugin with ${state}`, t => {
    rejects(t, edit => edit('source/plugins/developer-tooling/plugin.json', change),
      new RegExp(`^ERROR source/plugins/developer-tooling/plugin\\.json: ${message}$`, 'mu'));
  });
}

/**
 * @param {{ name: string, presentation?: unknown, dependsOn?: object[] }[]} entries
 * @param {string} name
 */
const entry = (entries, name) => named(entries, name);

/** @type {readonly (readonly [string, unknown])[]} */
const unusableLooks = [['text', 'Ast Grep'], ['null', null], ['a list', []]];
for (const [state, presentation] of unusableLooks) {
  test(`rejects a skill whose presentation is ${state}`, t => {
    rejects(t, edit => edit('source/plugins/developer-tooling/plugin.json', manifest => {
      entry(manifest.skills, 'ast-grep').presentation = presentation;
    }), /^ERROR source\/plugins\/developer-tooling\/plugin\.json: skill ast-grep: presentation must be an object$/mu);
  });
}

const shownSkill = { type: 'SKILL', name: 'cli-creator', path: 'skills/cli-creator',
  source: { type: 'LOCAL_SOURCE', path: './' }, presentation: { displayName: 'Other' } };
const developer = 'source/plugins/developer-tooling/plugin.json';
const market = 'source/adaptable.marketplace.json';
const guard = 'source/hooks/generated-edit-guard.hook.json';
/** @type {readonly (readonly [string, string, string, (value: any) => void])[]} */
const misplacedLooks = [
  ['an agent', developer, 'AGENT openapi-contract-rater',
    plugin => { entry(plugin.agents, 'openapi-contract-rater').presentation = {}; }],
  ['an agent among the skills', developer, 'AGENT openapi-contract-rater',
    plugin => { plugin.skills.push({ ...entry(plugin.agents, 'openapi-contract-rater'), presentation: {} }); }],
  ['a skill among the agents', developer, 'SKILL cli-creator', plugin => { plugin.agents.push(shownSkill); }],
  ['a dependency in a plugin', developer, 'SKILL cli-creator',
    plugin => { entry(plugin.skills, 'ast-grep').dependsOn = [shownSkill]; }],
  ['a skill of the marketplace', market, 'SKILL ast-grep',
    value => { entry(value.skills, 'ast-grep').presentation = {}; }],
  ['a dependency in the marketplace', market, 'SKILL cli-creator',
    value => { entry(value.skills, 'ast-grep').dependsOn = [shownSkill]; }],
  ['a dependency of a hook file', guard, 'SKILL cli-creator', hook => { hook.dependsOn = [shownSkill]; }],
];
for (const [place, file, reference, change] of misplacedLooks) {
  test(`rejects the presentation of ${place}`, t => {
    rejects(t, edit => edit(file, change), new RegExp(
      `^ERROR ${file.replaceAll('.', '\\.')}: ${reference}: a presentation belongs to the skill in the skills of its plugin$`, 'mu'));
  });
}

test('rejects a reference that is no object, and names its file', t => {
  rejects(t, edit => edit(developer, plugin => { plugin.agents = ['x']; }),
    /^ERROR source\/plugins\/developer-tooling\/plugin\.json: invalid primitive reference$/mu);
});

test('a skill looks the same in each plugin that carries it', t => {
  const { presentation: _, ...carried } = shownSkill;
  checks(t, (edit, fixture) => {
    edit(guard, hook => { hook.dependsOn = [carried]; });
    // `python-tooling` comes before `cli-creator` in its plugin, so the closure meets this reference first.
    edit(market, value => { entry(value.skills, 'python-tooling').dependsOn = [carried]; });
    const admitted = spawnSync(process.execPath, [path.join(root, 'tools/source-admission.mjs'), fixture], { encoding: 'utf8' });
    assert.equal(admitted.status, 0, admitted.stderr);
    /** @type {{ name: string, references: { name: string, presentation?: { displayName: string } }[] }[]} */
    const plugins = JSON.parse(admitted.stdout).plugins;
    const looks = plugins.flatMap(plugin => plugin.references.filter(ref => ref.name === 'cli-creator')
      .map(ref => [plugin.name, ref.presentation?.displayName]));
    assert.deepEqual(looks, [['software-engineering', 'CLI Creator'], ['developer-tooling', 'CLI Creator']]);
  });
});

test('accepts reuse of a canonical instruction across plugins', t => {
  checks(t, edit => edit('source/plugins/repository-knowledge/plugin.json', plugin => {
    plugin.instructions.push({ type: 'INSTRUCTION', name: 'type-driven-design', path: 'instructions/type-driven-design.md', source: { type: 'LOCAL_SOURCE', path: './' } });
  }));
});

test('rejects duplicate identities in the standalone marketplace', t => {
  rejects(t, edit => edit('source/adaptable.marketplace.json', market => {
    market.skills.push(structuredClone(market.skills[0]));
  }), /duplicate marketplace SKILL/i);
});

test('rejects a skill that two plugins reference directly', t => {
  rejects(t, edit => edit('source/plugins/kotlin-engineering/plugin.json', plugin => {
    plugin.skills.push({ type: 'SKILL', name: 'directory-design', path: 'skills/directory-design', source: { type: 'LOCAL_SOURCE', path: './' } });
  }), /source\/plugins\/kotlin-engineering\/plugin\.json, source\/plugins\/software-engineering\/plugin\.json: directory-design is referenced by 2 plugins; reference each skill from one plugin/);
});

// The validator owns this rule. The catalog module resolves the closure of each plugin without it.
test('only the validator rejects a shared skill; the catalog resolves it for both plugins', t => {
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

const marketplaceResource = named(loadCatalog(root).marketplace.resources, 'pkl-agent-runtime');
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
    plugin.hooks.push({ type: 'HOOK', name: 'generated-edit-guard', path: 'hooks/generated-edit-guard.hook.json', source: { type: 'LOCAL_SOURCE', path: './' } });
  }));
});

test('rejects duplicate hook activation in a profile', t => {
  rejects(t, edit => {
    edit('source/plugins/repository-knowledge/plugin.json', plugin => {
      plugin.hooks.push({ type: 'HOOK', name: 'generated-edit-guard', path: 'hooks/generated-edit-guard.hook.json', source: { type: 'LOCAL_SOURCE', path: './' } });
    });
    edit('source/profiles/agent-authoring-default.json', profile => profile.plugins.push('repository-knowledge'));
  }, /agent-authoring-default: selected plugins activate HOOK\/generated-edit-guard multiple times/);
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
  fs.cpSync(path.join(root, 'tools'), path.join(fixture, 'tools'), { recursive: true });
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

for (const [field, value] of Object.entries({ codexMcpServers: './.mcp.json', skillz: [], constructor: {} }))
  test(`rejects the unsupported plugin manifest key ${field}`, t => {
    rejects(t, edit => edit('source/plugins/developer-tooling/plugin.json', plugin => {
      plugin[field] = value;
    }), exactly(`source/plugins/developer-tooling/plugin.json: unsupported key ${field}`));
  });

for (const [field, value] of Object.entries({ codexActivation: 'opt-in', copilotActivation: 'automatic', constructor: {} }))
  test(`rejects the unsupported hook declaration key ${field}`, t => {
    rejects(t, edit => edit('source/hooks/generated-edit-guard.hook.json', hook => {
      hook[field] = value;
    }), exactly(`source/hooks/generated-edit-guard.hook.json: unsupported key ${field}`));
  });

// The emitter ships a resource of a plugin as a file, so the manifest can name one.
test('accepts a plugin manifest that names a resource', t => {
  checks(t, edit => edit('source/plugins/kotlin-engineering/plugin.json', plugin => {
    plugin.resources = [marketplaceResource];
  }));
});

test('rejects a Codex MCP file beside a plugin manifest', t => {
  rejects(t, (_edit, fixture) => {
    fs.writeFileSync(path.join(fixture, 'source/plugins/developer-tooling/.mcp.json'), '{"mcpServers":{}}');
  }, exactly('developer-tooling: plugin directories are composition-only'));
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
  rejects(t, edit => edit('source/hooks/agent-conduct-context.hook.json', hook => {
    hook.dependsOn.pop();
  }), /instruction arguments must exactly match canonical instruction dependencies/);
});

const contextHook = 'source/hooks/agent-conduct-context.hook.json';
const everySource = ['STARTUP', 'RESUME', 'CLEAR', 'COMPACT', 'FORK'];

for (const [omission, sources] of Object.entries({
  'one source': { type: 'ONLY', names: ['STARTUP'] },
  'the fork source': { type: 'ONLY', names: everySource.slice(0, -1) },
  'a list of sources': { type: 'EVERY' },
}))
  test(`rejects an instruction context that misses ${omission}`, t => {
    rejects(t, edit => edit(contextHook, hook => { hook.bindings.bindings[0].sources = sources; }),
      /agent-conduct-context: instruction context must cover the complete SessionStart lifecycle/);
  });

test('rejects an instruction context at another event', t => {
  rejects(t, edit => edit(contextHook, hook => { hook.bindings.bindings[0].event = 'PROMPT_SUBMIT'; }),
    /agent-conduct-context: instruction context must cover the complete SessionStart lifecycle/);
});

for (const [form, command] of Object.entries({
  'a path that no host roots': 'uv run --no-config --frozen --script hooks/skill-route.py',
  'another launcher': 'python3 "$XCHG_PLUGIN_ROOT/hooks/skill-route.py"',
  'the settings of uv': 'uv run --locked --script "$XCHG_PLUGIN_ROOT/hooks/skill-route.py"',
  'a second command': 'uv run --no-config --frozen --script "$XCHG_PLUGIN_ROOT/hooks/skill-route.py" && true',
}))
  test(`rejects a hook command with ${form}`, t => {
    rejects(t, edit => edit('source/hooks/skill-route.hook.json', hook => { hook.bindings.bindings[0].command = command; }),
      /skill-route\.hook\.json: hook command must be uv run --no-config --frozen --script/);
  });

test('rejects a hook without a binding', t => {
  rejects(t, edit => edit(contextHook, hook => { hook.bindings.bindings = []; }),
    /agent-conduct-context\.hook\.json: each binding of hook agent-conduct-context must state a command/);
});

test('rejects a hook with one binding that has no command', t => {
  rejects(t, edit => edit('source/hooks/skill-route.hook.json', hook => { delete hook.bindings.bindings[1].command; }),
    /skill-route\.hook\.json: each binding of hook skill-route must state a command/);
});

for (const field of ['path', 'claudeActivation'])
  test(`rejects the retired hook field ${field}`, t => {
    rejects(t, edit => edit(contextHook, hook => { hook[field] = 'automatic'; }),
      new RegExp(`agent-conduct-context\\.hook\\.json: unsupported key ${field}\\n`));
  });

test('rejects an execution scenario that expects a primitive outside the source', t => {
  rejects(t, edit => edit('source/evals/promptfoo/execution/software-engineering.json', benchmark => {
    benchmark.scenarios[0].expectedPrimitive.name = 'retired-skill';
  }), /expected SKILL retired-skill does not exist in source/);
});
