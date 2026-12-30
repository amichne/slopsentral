#!/usr/bin/env node
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { Ajv2020 } from 'ajv/dist/2020.js';

const assets = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../assets');
const digest = '5891b5b522d5df086d0ff0b110fbd9d21bb4fc7163af34d08286a2e846f6be03';
const schema = JSON.parse(readFileSync(path.join(assets, 'artifact-result.schema.json'), 'utf8'));
const validate = new Ajv2020({ strict: true, allErrors: true }).compile(schema);
function checkSchema() {
  let checked = 0;
  for (const example of schema.examples) {
    assert.equal(validate(example), true, JSON.stringify(validate.errors));
    checked++;
  }
  // Expectations come from the named invariant, not generated schema fields.
  /** @type {[string, unknown, string][]} */
  const invalid = [
    ['missing discriminator', { sha256: digest }, 'required'],
    ['unknown case', { type: 'RETRY_LATER' }, 'const'],
    ['lowercase case', { type: 'published', sha256: digest }, 'const'],
    ['missing case evidence', { type: 'PUBLISHED' }, 'required'],
    ['nullable evidence', { type: 'PUBLISHED', sha256: null }, 'type'],
    ['invalid digest length', { type: 'PUBLISHED', sha256: 'abc' }, 'minLength'],
    ['invalid digest alphabet', { type: 'PUBLISHED', sha256: 'g'.repeat(64) }, 'pattern'],
    ['mixed cases', { type: 'PUBLISHED', sha256: digest, reason: 'EMPTY_CONTENT' }, 'additionalProperties'],
    ['unknown property', { type: 'PUBLISHED', sha256: digest, debug: true }, 'additionalProperties'],
    ['unknown failure reason', { type: 'INPUT_REJECTED', reason: 'SOMETHING' }, 'enum'],
    ['unknown stage', { type: 'STAGE_FAILED', stage: 'UNKNOWN', exit_status: 73 }, 'enum'],
    ['success as failure', { type: 'STAGE_FAILED', stage: 'COPY', exit_status: 0 }, 'minimum'],
    ['unbounded status', { type: 'STAGE_FAILED', stage: 'COPY', exit_status: 256 }, 'maximum'],
    ['missing mismatch evidence', { type: 'CHECKSUM_MISMATCH', expected: digest }, 'required'],
    ['lost cleanup outcome', { type: 'CLEANUP_FAILED', exit_status: 79 }, 'required'],
    ['nested cleanup fiction', { type: 'CLEANUP_FAILED', exit_status: 79,
      outcome: { type: 'CLEANUP_FAILED', outcome: { type: 'PUBLISHED', sha256: digest }, exit_status: 79 } }, 'const'],
  ];
  for (const [name, value, keyword] of invalid) {
    assert.equal(validate(value), false, `${name} must be rejected`);
    assert.ok(validate.errors?.some(error => error.keyword === keyword),
      `${name}: expected ${keyword}; got ${JSON.stringify(validate.errors)}`);
    checked++;
  }
  return checked;
}

export function checkProofExamples() {
  return { type: 'PROOF_EXAMPLES_CHECKED', schema_cases: checkSchema() };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  assert.equal(process.argv.length, 2, 'Usage: node check-proof-examples.mjs');
  console.log(JSON.stringify(checkProofExamples()));
}
