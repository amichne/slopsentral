import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { currentSourceLocalPaths, currentSourceEvidenceFindings } from '../routing-source-evidence.mjs';
import { required } from './fixtures/required.mjs';
import { validPaths, invalidPaths, wrappedPaths, nonlocalReferences, controlReferences } from './fixtures/current-source-paths.mjs';

const repo = path.resolve(import.meta.dirname, '../..');
/** @param {string} file */
const read = file => JSON.parse(fs.readFileSync(file, 'utf8'));
const rootEvidence = validPaths;
const invalidEvidence = [...invalidPaths, ...wrappedPaths];

test('current evidence rejects the control-character matrix before reference-file lookup', t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'routing-control-source-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  fs.mkdirSync(path.join(root, 'docs'));
  fs.writeFileSync(path.join(root, 'docs/\nREADME.md'), 'existing newline filename\n');
  const references = [...controlReferences, 'docs/\nREADME.md'];
  const source = { type: 'CURRENT_SOURCE', evidenceRefs: references };
  assert.deepEqual(currentSourceLocalPaths(source), references, 'freezing must admit every malformed reference for rejection');
  const findings = currentSourceEvidenceFindings(source, root, 'fixture');
  assert.equal(findings.length, references.length);
  assert.ok(findings.every(finding => finding.includes('unsupported control characters')));
  for (const type of ['CODEX_SESSION', 'MEMORY_INDEX', 'USER_CLARIFICATION', 'LOCAL_VALIDATION'])
    assert.deepEqual(currentSourceEvidenceFindings({ ...source, type }, root, 'fixture'), []);
});

test('current Astra scenarios route to surviving skills', () => {
  const document = fs.readFileSync(path.join(repo, 'source/evals/astra-workstreams.md'), 'utf8');
  const rows = document.split('\n').filter(line => line.startsWith('| ')).slice(2);
  assert.ok(rows.length > 0);
  for (const row of rows) {
    const name = required(row.split('|')[2], 'skill column').trim();
    assert.ok(fs.existsSync(path.join(repo, 'source/skills', name, 'SKILL.md')), name);
  }
});

test('every CURRENT_SOURCE repository path names an existing file', () => {
  const missing = [];
  for (const file of fs.readdirSync(path.join(repo, 'source/evals/routing'))) {
    if (!file.endsWith('.json')) continue;
    for (const entry of read(path.join(repo, 'source/evals/routing', file)).cases ?? []) {
      if (entry.source.type !== 'CURRENT_SOURCE') continue;
      for (const ref of currentSourceLocalPaths(entry.source)) {
        if (!fs.existsSync(path.join(repo, ref))) missing.push(`${entry.id}: ${ref}`);
      }
    }
  }
  assert.deepEqual(missing, []);
});

for (const script of ['validate-source-graph.mjs', 'run-routing-evals.mjs']) {
  test(`${script} accepts root files and rejects each missing current root file`, t => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'routing-root-source-'));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    for (const entry of ['source', 'tools', 'docs', '.github']) {
      fs.cpSync(path.join(repo, entry), path.join(root, entry), { recursive: true,
        filter: item => !item.split(path.sep).some(part => ['__pycache__', 'node_modules'].includes(part)) });
    }
    const file = path.join(root, 'source/evals/routing/pkl-engineering-workflows.json');
    const corpus = read(file);
    const original = structuredClone(corpus);
    corpus.cases[0].source.evidenceRefs = rootEvidence;
    fs.writeFileSync(file, JSON.stringify(corpus));
    for (const ref of rootEvidence) {
      fs.mkdirSync(path.dirname(path.join(root, ref)), { recursive: true });
      fs.writeFileSync(path.join(root, ref), 'current evidence\n');
    }
    const run = () => spawnSync(process.execPath,
      [path.join(repo, 'tools', script), '--repo', root], { encoding: 'utf8' });
    const baseline = run();
    assert.equal(baseline.status, 0, baseline.stdout + baseline.stderr);
    // One case for each path: one run must name a rejection for every case, so no path can hide behind another.
    /** @param {string[]} references */
    const cite = references => {
      const [template] = original.cases;
      const added = references.map((ref, index) => ({ ...template, id: `matrix-${index}`,
        source: { ...template.source, evidenceRefs: [ref] } }));
      fs.writeFileSync(file, JSON.stringify({ ...original, cases: [...original.cases, ...added] }));
      return references.map((ref, index) => ({ ref, owner: script === 'validate-source-graph.mjs'
        ? `cases[${original.cases.length + index}]: ` : `:matrix-${index}: ` }));
    };
    const cases = cite(rootEvidence);
    for (const ref of rootEvidence) fs.unlinkSync(path.join(root, ref));
    const unavailable = run();
    assert.equal(unavailable.status, 1, unavailable.stdout + unavailable.stderr);
    for (const { ref, owner } of cases)
      assert.ok((unavailable.stdout + unavailable.stderr)
        .includes(`${owner}CURRENT_SOURCE evidence file is unavailable: ${ref}\n`), ref);
    for (const ref of rootEvidence) fs.writeFileSync(path.join(root, ref), 'current evidence\n');
    const invalid = cite(invalidEvidence);
    const rejected = run();
    assert.equal(rejected.status, 1, rejected.stdout + rejected.stderr);
    for (const { ref, owner } of invalid) {
      const output = rejected.stdout + rejected.stderr;
      assert.ok(output.includes(`${owner}CURRENT_SOURCE evidence path is invalid: ${ref}\n`)
        || output.includes(`${owner}CURRENT_SOURCE evidence reference has unsupported control characters: `),
      `${JSON.stringify(ref)} must have its own rejection`);
    }
    // A single invalid path must fail the command without help from the other cases.
    corpus.cases[0].source.evidenceRefs = [invalidEvidence[0]];
    fs.writeFileSync(file, JSON.stringify(corpus));
    const single = run();
    assert.equal(single.status, 1, single.stdout + single.stderr);
    assert.ok((single.stdout + single.stderr).includes(`CURRENT_SOURCE evidence path is invalid: ${invalidEvidence[0]}\n`));
    fs.writeFileSync(path.join(root, 'docs/\nREADME.md'), 'existing newline filename\n');
    corpus.cases[0].source.evidenceRefs = [...controlReferences, 'docs/\nREADME.md'];
    fs.writeFileSync(file, JSON.stringify(corpus));
    const controls = run();
    assert.equal(controls.status, 1, controls.stdout + controls.stderr);
    assert.match(controls.stdout + controls.stderr, /unsupported control characters/);
  });

  test(`${script} rejects missing current evidence and preserves historical evidence`, t => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'routing-current-source-'));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    for (const entry of ['source', 'tools', 'docs', '.github']) {
      fs.cpSync(path.join(repo, entry), path.join(root, entry), { recursive: true,
        filter: item => !item.split(path.sep).some(part => ['__pycache__', 'node_modules'].includes(part)) });
    }
    const file = path.join(root, 'source/evals/routing/pkl-engineering-workflows.json');
    const corpus = read(file);
    const run = () => spawnSync(process.execPath,
      [path.join(repo, 'tools', script), '--repo', root], { encoding: 'utf8' });
    const save = () => fs.writeFileSync(file, JSON.stringify(corpus));
    const baseline = run();
    assert.equal(baseline.status, 0, baseline.stdout + baseline.stderr);
    const missing = 'source/skills/missing-evidence/SKILL.md';
    corpus.cases[0].source.evidenceRefs = [missing];
    save();
    const rejected = run();
    assert.equal(rejected.status, 1, rejected.stdout + rejected.stderr);
    assert.match(rejected.stdout + rejected.stderr, /CURRENT_SOURCE.*missing-evidence/);
    corpus.cases[0].source.type = 'LOCAL_VALIDATION';
    save();
    const historical = run();
    assert.equal(historical.status, 0, historical.stdout + historical.stderr);
  });
}

test('root evidence uses the same canonical path rules as nested evidence', t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'routing-canonical-source-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  fs.mkdirSync(path.join(root, 'docs'));
  fs.mkdirSync(path.join(root, '..directory'));
  fs.writeFileSync(path.join(root, '..directory/evidence'), 'evidence\n');
  fs.writeFileSync(path.join(root, 'README.md'), 'evidence\n');
  for (const ref of invalidEvidence) {
    const findings = currentSourceEvidenceFindings({ type: 'CURRENT_SOURCE', evidenceRefs: [ref] }, root, 'fixture');
    assert.equal(findings.length, 1);
    assert.match(findings[0] ?? '', /CURRENT_SOURCE evidence (?:path is invalid|reference has unsupported control characters)/);
  }
  assert.deepEqual(currentSourceEvidenceFindings({ type: 'CURRENT_SOURCE',
    evidenceRefs: ['..directory/evidence'] }, root, 'fixture'), []);
});

test('URI, descriptive, and historical references keep their nonlocal meaning', t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'routing-nonlocal-source-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const nonlocal = nonlocalReferences;
  const source = { type: 'CURRENT_SOURCE', evidenceRefs: nonlocal };
  assert.deepEqual(currentSourceLocalPaths(source), []);
  assert.deepEqual(currentSourceEvidenceFindings(source, root, 'fixture'), []);
  for (const type of ['CODEX_SESSION', 'MEMORY_INDEX', 'USER_CLARIFICATION', 'LOCAL_VALIDATION']) {
    const historical = { type, evidenceRefs: [...rootEvidence, ...invalidEvidence, 'docs/missing-evidence.md'] };
    assert.deepEqual(currentSourceLocalPaths(historical), []);
    assert.deepEqual(currentSourceEvidenceFindings(historical, root, 'fixture'), []);
  }
});
