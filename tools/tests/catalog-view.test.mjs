import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import Ajv2020 from 'ajv/dist/2020.js';
import { auditCatalog, auditProfileComposition, catalogReport, loadCatalog, pluginClosure, renderCatalog, renderClaudeMarketplace, renderInstallationCatalog } from '../catalog.mjs';
const root = path.resolve(import.meta.dirname, '../..');
const catalog = loadCatalog(root);

test('current catalog has no identity or closure failures', () => {
  assert.deepEqual(auditCatalog(catalog), []);
});

test('generated catalog matches its manifest-derived view', () => {
  assert.equal(fs.readFileSync(path.join(root, 'source/CATALOG.md'), 'utf8'), renderCatalog(catalog));
  assert.equal(fs.readFileSync(path.join(root, 'source/INSTALLATION.md'), 'utf8'), renderInstallationCatalog(catalog));
  assert.equal(fs.readFileSync(path.join(root, '.claude-plugin/marketplace.json'), 'utf8'), renderClaudeMarketplace(catalog));
});

test('a profile includes exactly its selected plugins and rejects unknown profiles', () => {
  const profile = catalog.profiles.find(p => p.name === 'documentation-default');
  const report = catalogReport(catalog, profile.name);
  assert.deepEqual(report.plugins.map(p => p.name).sort(), [...profile.plugins].sort());
  assert.ok(!report.plugins.some(p => p.name === 'software-engineering'));
  assert.throws(() => catalogReport(catalog, 'unknown-profile'), /unknown profile/);
});

test('repeated dependency edges inside one plugin are idempotent', () => {
  const kotlin = catalog.plugins.find(p => p.name === 'kotlin-engineering');
  const before = pluginClosure(catalog, kotlin);
  const after = pluginClosure(catalog, { ...kotlin, skills: [...kotlin.skills, ...kotlin.skills] });
  assert.deepEqual([...after.refs.keys()], [...before.refs.keys()]);
  assert.deepEqual(after.findings, []);
});

test('a dependency cycle is rejected, not silently truncated', () => {
  const modified = { ...catalog, definitions: new Map(catalog.definitions) };
  const hook = structuredClone(modified.definitions.get('HOOK/generated-edit-guard'));
  hook.dependsOn = [structuredClone(hook)];
  modified.definitions.set('HOOK/generated-edit-guard', hook);
  assert.ok(auditCatalog(modified).some(f => /dependency cycle/.test(f)));
});

test('Astra defaults do not require unrelated skill reads', () => {
  for (const name of ['kotlin-repo-default', 'intellij-plugin-default', 'local-development-default', 'documentation-default']) {
    const profile = catalog.profiles.find(p => p.name === name);
    assert.ok(!profile.plugins.includes('skill-read-policy'));
    assert.equal(profile.hookPolicy.mode, 'ADVISORY');
  }
});

test('new standalone skills have bounded procedures and portable local references', () => {
  for (const name of ['type-driven-design', 'python-tooling', 'mise-project-tooling', 'technical-documentation', 'skill-primitive-authoring', 'plugin-composition-authoring', 'cli-creator', 'lsp-management', 'ast-grep']) {
    const folder = path.join(root, 'source/skills', name);
    const text = fs.readFileSync(path.join(folder, 'SKILL.md'), 'utf8');
    assert.ok(text.trim().split(/\s+/u).length <= 550, `${name}: move details to references`);
    for (const match of text.matchAll(/\]\((references\/[^)#]+)(?:#[^)]*)?\)/g)) {
      assert.ok(fs.existsSync(path.join(folder, match[1])), `${name}: missing ${match[1]}`);
    }
  }
});


test('canonical dependencies are traversed even when the plugin reference omits them', () => {
  const marketplace = structuredClone(catalog.marketplace);
  const target = marketplace.skills.find(ref => ref.name === 'mise-project-tooling');
  target.dependsOn = [marketplace.skills.find(ref => ref.name === 'manage-json-schemas')];
  const modified = { ...catalog, marketplace };
  assert.deepEqual(auditCatalog(modified), []);
  const closure = pluginClosure(modified, modified.plugins.find(p => p.name === 'software-engineering'));
  assert.ok(closure.refs.has('SKILL/manage-json-schemas'));
});

test('a repeated dependency identity cannot hide a conflicting source location', () => {
  const plugin = catalog.plugins.find(p => p.name === 'software-engineering');
  const ref = plugin.skills[0];
  const closure = pluginClosure(catalog, { ...plugin, skills: [ref, { ...ref, path: 'skills/not-canonical' }] });
  assert.ok(closure.findings.some(f => /conflicting dependency locations/.test(f)));
});

test('catalog reports distinguish all-plugin and profile selections', () => {
  assert.deepEqual(catalogReport(catalog).selection, { type: 'ALL_PLUGINS' });
  const report = catalogReport(catalog, 'documentation-default');
  assert.deepEqual(report.selection, { type: 'WORKFLOW_PROFILE', name: 'documentation-default' });
  assert.equal(report.type, 'CATALOG_REPORT');
  assert.equal(report.totals.type, 'CATALOG_TOTALS');
  assert.equal(report.totals.instructionWords, report.plugins.reduce((sum, p) => sum + p.instructionWords, 0));
});

test('a repeated identity cannot hide additional dependency edges', () => {
  const plugin = catalog.plugins.find(p => p.name === 'software-engineering');
  const repeated = plugin.skills.find(ref => ref.name === 'semantic-ratchet');
  const foreign = catalog.marketplace.skills.find(ref => ref.name === 'manage-json-schemas');
  const modified = { ...catalog, plugins: catalog.plugins.map(p => p !== plugin ? p : {
    ...p, skills: [repeated, ...p.skills.filter(ref => ref !== repeated).map(ref => ref.name !== 'mise-project-tooling' ? ref : {
      ...ref, dependsOn: [{ ...repeated, dependsOn: [foreign] }],
    })],
  }) };
  assert.deepEqual(auditCatalog(modified), []);
  const closure = pluginClosure(modified, modified.plugins.find(p => p.name === 'software-engineering'));
  assert.ok(closure.refs.has('SKILL/manage-json-schemas'));
});

test('reused assets expose every composing plugin with unique source counts', () => {
  const report = catalogReport(catalog);
  assert.equal(report.schemaVersion, 3);
  const shell = report.assets.find(asset => asset.primitiveType === 'SKILL' && asset.name === 'python-tooling');
  assert.deepEqual(shell.plugins, ['developer-tooling', 'software-engineering']);
  assert.equal(shell.path, 'skills/python-tooling');
  const shared = catalog.marketplace.instructions.find(ref => ref.name === 'kotlin-engineering');
  const composeInto = names => ({ ...catalog, plugins: catalog.plugins.map(p => !names.includes(p.name) ? p : {
    ...p, instructions: [...p.instructions, shared],
  }) });
  const once = composeInto(['repository-knowledge']);
  const reusedCatalog = composeInto(['repository-knowledge', 'developer-tooling']);
  assert.deepEqual(auditCatalog(reusedCatalog), []);
  assert.ok(catalogReport(once).totals.instructionWords > report.totals.instructionWords);
  const reused = catalogReport(reusedCatalog);
  assert.equal(reused.totals.instructionWords, catalogReport(once).totals.instructionWords);
  assert.ok(reused.plugins.reduce((sum, p) => sum + p.instructionWords, 0) > reused.totals.instructionWords);
  const profile = catalogReport(catalog, 'agent-authoring-default');
  assert.deepEqual(profile.assets.find(asset => asset.name === 'python-tooling').plugins,
    ['developer-tooling', 'software-engineering']);
});

test('report v3 validates and rejects unknown asset kinds or ambiguous composition', () => {
  const ajv = new Ajv2020({ strict: false });
  const schema = JSON.parse(fs.readFileSync(path.join(root, 'source/schemas/catalog/catalog.schema.json'), 'utf8'));
  const validate = ajv.compile(schema);
  const report = catalogReport(catalog);
  assert.ok(validate(report), JSON.stringify(validate.errors));
  for (const mutate of [
    value => { value.schemaVersion = 1; },
    value => { value.schemaVersion = 2; },
    value => { value.assets[0].primitiveType = 'UNKNOWN'; },
    value => { value.assets[0].plugins.push(value.assets[0].plugins[0]); },
    value => { delete value.assets; },
  ]) {
    const invalid = structuredClone(report);
    mutate(invalid);
    assert.equal(validate(invalid), false);
  }
});

test('profile hook activation includes dependencies and fails closed on missing definitions', () => {
  const modified = { ...catalog, definitions: new Map(catalog.definitions) };
  const sourceHook = catalog.marketplace.hooks.find(ref => ref.name === 'generated-edit-guard');
  // Only Software Engineering composes hooks, so give a second plugin a standalone carrier.
  const carrierRef = catalog.marketplace.hooks.find(ref => ref.name === 'source-graph-valid');
  const carrier = structuredClone(modified.definitions.get('HOOK/source-graph-valid'));
  carrier.dependsOn = [...carrier.dependsOn ?? [], sourceHook];
  modified.definitions.set('HOOK/source-graph-valid', carrier);
  modified.plugins = catalog.plugins.map(p => p.name !== 'repository-knowledge' ? p
    : { ...p, hooks: [...p.hooks ?? [], carrierRef] });
  const profile = { name: 'shared-hook', plugins: ['software-engineering', 'repository-knowledge'] };
  assert.match(auditProfileComposition(modified, profile).join('\n'), /activate HOOK\/generated-edit-guard multiple times/);
  modified.definitions.delete('HOOK/generated-edit-guard');
  assert.match(auditProfileComposition(modified, profile).join('\n'), /missing canonical hook definition/);
});

test('a report cannot silently erase a conflicting canonical location', () => {
  const modified = { ...catalog, plugins: catalog.plugins.map(p => p.name !== 'developer-tooling' ? p : {
    ...p, skills: p.skills.map(ref => ref.name !== 'python-tooling' ? ref : { ...ref, path: 'skills/semantic-ratchet' }),
  }) };
  assert.throws(() => catalogReport(modified), /differs from its canonical marketplace reference/);
});
