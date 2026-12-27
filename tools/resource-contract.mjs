import fs from 'node:fs';
import { Ajv2020 } from 'ajv/dist/2020.js';

/** @import { Reference } from './source-types.mts' */

const schema = JSON.parse(fs.readFileSync(new URL('../source/schemas/primitives/resource-reference.schema.json', import.meta.url), 'utf8'));
const validate = /** @type {import('ajv').ValidateFunction<Reference>} */ (
  new Ajv2020({ strict: true, allErrors: true }).compile(schema));

/**
 * @param {Reference} value
 * @returns {Readonly<Reference>}
 */
function freezeReference(value) {
  return Object.freeze({ type: /** @type {const} */ ('RESOURCE'), name: value.name,
    source: Object.freeze({ type: 'LOCAL_SOURCE', path: './' }), path: value.path,
    ...(value.dependsOn ? { dependsOn: value.dependsOn.map(freezeReference) } : {}) });
}

/**
 * Resource references name regular authored files; they never declare workflows.
 * @param {unknown} value
 * @returns {{ type: 'RESOURCE_REFERENCE_VALID', reference: Readonly<Reference> }
 *   | { type: 'RESOURCE_REFERENCE_REJECTED', reason: 'INVALID_REFERENCE',
 *       diagnostics: { path: string, keyword: string }[] }}
 */
export function validateResourceReference(value) {
  if (validate(value)) return { type: 'RESOURCE_REFERENCE_VALID', reference: freezeReference(value) };
  return { type: 'RESOURCE_REFERENCE_REJECTED', reason: 'INVALID_REFERENCE',
    diagnostics: (validate.errors ?? []).slice(0, 8).map(({ instancePath, keyword }) => ({ path: instancePath, keyword })) };
}
