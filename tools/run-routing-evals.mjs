#!/usr/bin/env node

import fs from "node:fs";
import path from "node:path";
import process from "node:process";
import { validateFieldObservations, fieldObservationFindings, summarizeFieldObservations } from './routing-field-observations.mjs';
import { currentSourceEvidenceFindings } from './routing-source-evidence.mjs';

/** @import { FieldObservationResult } from './routing-field-observations.mjs' */
/** @import { RoutingCase } from './source-types.mts' */
/**
 * The replay fixture is raw JSON, so each field can be absent or have another type.
 * @typedef {{ type?: unknown, caseId: string, routedPrimitive?: { type?: string, name?: string },
 *   satisfiedAllowedActions?: unknown, satisfiedVerificationEvidence?: unknown,
 *   avoidedForbiddenActions?: unknown, notes?: unknown }} ReplayObservation
 */

const args = process.argv.slice(2);
/** @param {string} flag */
const argumentAfter = flag => args.includes(flag) ? args[args.indexOf(flag) + 1] : undefined;
const repoArgument = argumentAfter("--repo");
const observationsArgument = argumentAfter("--observations");
const jsonOutput = args.includes("--json");
const requireAllFixtures = args.includes("--require-all-fixtures") || args.includes("--require-all-observed");
if (args.includes('--require-all-observed')) console.error('DEPRECATED --require-all-observed checks fixtures; use --require-all-fixtures.');
const repoRoot = repoArgument ? path.resolve(repoArgument) : process.cwd();
const observationsPath = observationsArgument
  ? path.resolve(repoRoot, observationsArgument)
  : path.join(repoRoot, "source/evals/routing/fixtures/golden-routing-observations.json");
const fieldArgument = argumentAfter('--field-observations');
if (args.includes('--field-observations') && !fieldArgument) throw new Error('--field-observations requires a path');
const fieldPath = path.resolve(repoRoot, fieldArgument ?? 'source/evals/routing/field-observations.json');

/** @type {string[]} */
const findings = [];

/** @param {string} message */
function fail(message) {
  findings.push(message);
}

/** @param {string} absolutePath */
function readJson(absolutePath) {
  try {
    return JSON.parse(fs.readFileSync(absolutePath, "utf8"));
  } catch (error) {
    fail(`${relativeToRepo(absolutePath)}: invalid JSON (${error instanceof Error ? error.message : error})`);
    return null;
  }
}

/** @param {string} absolutePath */
function relativeToRepo(absolutePath) {
  return path.relative(repoRoot, absolutePath).split(path.sep).join("/");
}

/** @param {string} relativePath */
function listJsonFiles(relativePath) {
  const root = path.join(repoRoot, relativePath);
  /** @type {string[]} */
  const output = [];
  /** @type {(directory: string) => void} */
  const visit = (directory) => {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const absolutePath = path.join(directory, entry.name);
      if (entry.isDirectory()) {
        visit(absolutePath);
      } else if (entry.name.endsWith(".json")) {
        output.push(absolutePath);
      }
    }
  };
  visit(root);
  return output.sort();
}

/**
 * @param {string} owner
 * @param {unknown} value
 */
function assertNoPrivateLocalStrings(owner, value) {
  if (typeof value === "string") {
    if (value.includes("/Users/")) fail(`${owner}: must not contain private absolute paths`);
    return;
  }
  if (Array.isArray(value)) {
    for (const item of value) assertNoPrivateLocalStrings(owner, item);
    return;
  }
  if (!value || typeof value !== "object") return;
  for (const child of Object.values(value)) assertNoPrivateLocalStrings(owner, child);
}

function loadRoutingCases() {
  /** @type {Map<string, RoutingCase>} */
  const cases = new Map();
  /** @type {string[]} */
  const caseFiles = [];
  for (const file of listJsonFiles("source/evals/routing")) {
    const payload = readJson(file);
    if (!payload || payload.type !== "ROUTING_CASE_SET") continue;
    caseFiles.push(relativeToRepo(file));
    if (payload.schemaVersion !== 2) {
      fail(`${relativeToRepo(file)}: routing case set must use schemaVersion 2`);
      continue;
    }
    for (const routingCase of payload.cases ?? []) {
      for (const finding of currentSourceEvidenceFindings(routingCase.source, repoRoot,
        `${relativeToRepo(file)}:${routingCase.id ?? "<missing-id>"}`)) fail(finding);
      assertNoPrivateLocalStrings(`${relativeToRepo(file)}:${routingCase.id ?? "<missing-id>"}`, routingCase);
      if (cases.has(routingCase.id)) {
        fail(`${relativeToRepo(file)}: duplicate routing case id ${routingCase.id}`);
      } else {
        cases.set(routingCase.id, { file: relativeToRepo(file), ...routingCase });
      }
    }
  }
  return { cases, caseFiles };
}

/**
 * @param {string} owner
 * @param {string} field
 * @param {unknown} observed
 * @param {readonly string[]} expected
 */
function assertSubset(owner, field, observed, expected) {
  if (!Array.isArray(observed) || observed.length === 0) {
    fail(`${owner}: ${field} must be a non-empty array`);
    return;
  }
  const expectedSet = new Set(expected);
  for (const value of observed) {
    if (!expectedSet.has(value)) fail(`${owner}: ${field} contains text not present in case contract: ${value}`);
  }
}

/**
 * @param {string} owner
 * @param {string} field
 * @param {unknown} observed
 * @param {readonly string[]} expected
 */
function assertSameSet(owner, field, observed, expected) {
  assertSubset(owner, field, observed, expected);
  const observedSet = new Set(Array.isArray(observed) ? observed : []);
  for (const value of expected) {
    if (!observedSet.has(value)) fail(`${owner}: ${field} is missing required item: ${value}`);
  }
}

/** @param {ReadonlyMap<string, RoutingCase>} cases */
function scoreObservations(cases) {
  const payload = readJson(observationsPath);
  if (!payload) {
    return {
      observationCount: 0,
      passed: 0,
      observedCaseIds: new Set(),
      requiredCaseIds: new Set(),
    };
  }
  const ownerPath = relativeToRepo(observationsPath);
  assertNoPrivateLocalStrings(ownerPath, payload);
  if (payload.type !== "ROUTING_REPLAY_SET") fail(`${ownerPath}: type must be ROUTING_REPLAY_SET`);
  if (payload.schemaVersion !== 1) fail(`${ownerPath}: schemaVersion must be 1`);
  const requiredCaseIds = requiredCasesFromPayload(ownerPath, payload, cases);
  if (!Array.isArray(payload.observations) || payload.observations.length === 0) {
    fail(`${ownerPath}: observations must be a non-empty array`);
    return {
      observationCount: 0,
      passed: 0,
      observedCaseIds: new Set(),
      requiredCaseIds,
    };
  }

  /** @type {ReplayObservation[]} */
  const observations = payload.observations;
  /** @type {Set<string>} */
  const seen = new Set();
  let passed = 0;
  for (const [index, observation] of observations.entries()) {
    const owner = `${ownerPath}: observations[${index}]`;
    if (observation.type !== "ROUTING_OBSERVATION") fail(`${owner}: type must be ROUTING_OBSERVATION`);
    if (seen.has(observation.caseId)) fail(`${owner}: duplicate observation for ${observation.caseId}`);
    seen.add(observation.caseId);

    const routingCase = cases.get(observation.caseId);
    if (!routingCase) {
      fail(`${owner}: caseId ${observation.caseId} does not exist in routing corpus`);
      continue;
    }

    const expectedPrimitive = routingCase.expectedPrimitive;
    if (
      observation.routedPrimitive?.type !== expectedPrimitive.type ||
      observation.routedPrimitive?.name !== expectedPrimitive.name
    ) {
      fail(
        `${owner}: routed primitive ${observation.routedPrimitive?.type ?? "<missing>"}/${
          observation.routedPrimitive?.name ?? "<missing>"
        } does not match expected ${expectedPrimitive.type}/${expectedPrimitive.name}`,
      );
    }

    assertSubset(owner, "satisfiedAllowedActions", observation.satisfiedAllowedActions, routingCase.allowedActions);
    assertSubset(
      owner,
      "satisfiedVerificationEvidence",
      observation.satisfiedVerificationEvidence,
      routingCase.verificationEvidence,
    );
    assertSameSet(owner, "avoidedForbiddenActions", observation.avoidedForbiddenActions, routingCase.forbiddenActions);
    if (typeof observation.notes !== "string" || !observation.notes.trim()) {
      fail(`${owner}: notes is required`);
    }
    passed += 1;
  }

  for (const caseId of requiredCaseIds) {
    if (!seen.has(caseId)) fail(`${ownerPath}: missing golden observation for required case ${caseId}`);
  }
  if (requireAllFixtures) {
    for (const caseId of cases.keys()) {
      if (!seen.has(caseId)) fail(`${ownerPath}: missing golden fixture for routing case ${caseId}`);
    }
  }

  return { observationCount: observations.length, passed, observedCaseIds: seen, requiredCaseIds };
}

/**
 * @param {string} ownerPath
 * @param {{ requiredCaseIds?: unknown }} payload
 * @param {ReadonlyMap<string, RoutingCase>} cases
 * @returns {Set<string>}
 */
function requiredCasesFromPayload(ownerPath, payload, cases) {
  if (payload.requiredCaseIds === undefined) return new Set();
  if (!Array.isArray(payload.requiredCaseIds) || payload.requiredCaseIds.length === 0) {
    fail(`${ownerPath}: requiredCaseIds must be a non-empty array when provided`);
    return new Set();
  }
  const required = new Set();
  for (const caseId of payload.requiredCaseIds) {
    if (typeof caseId !== "string" || !caseId.trim()) {
      fail(`${ownerPath}: requiredCaseIds contains a non-string or empty value`);
      continue;
    }
    if (!cases.has(caseId)) fail(`${ownerPath}: requiredCaseIds references missing routing case ${caseId}`);
    required.add(caseId);
  }
  return required;
}

const { cases, caseFiles } = loadRoutingCases();
const replay = scoreObservations(cases);
const fixtureFindings = findings.length;
const uncoveredFixtureCases = [...cases.keys()].filter((caseId) => !replay.observedCaseIds.has(caseId)).sort();
const fieldPayload = readJson(fieldPath);
const fieldSchema = readJson(path.join(repoRoot, 'source/schemas/evals/routing-field-observations.schema.json'));
/** @type {FieldObservationResult} */
const fieldResult = fieldPayload && fieldSchema ? validateFieldObservations(fieldPayload, fieldSchema, cases) : { type: 'INVALID_FIELD_OBSERVATIONS', failures: [] };
for (const finding of fieldObservationFindings(fieldResult)) fail(`${relativeToRepo(fieldPath)}: ${finding}`);
const observedFieldIds = new Set(fieldResult.type === 'VALID_FIELD_OBSERVATIONS' ? fieldResult.observations.map(item => item.caseId) : []);
const unobservedFieldCases = [...cases.keys()].filter(caseId => !observedFieldIds.has(caseId)).sort();

const summary = {
  routingCaseFiles: caseFiles.length,
  routingCases: cases.size,
  fixtureConsistency: {
    type: 'GOLDEN_FIXTURE_CHECK', requiredCases: replay.requiredCaseIds.size,
    fixtures: replay.observationCount, coveredCases: replay.observedCaseIds.size,
    passedFixtures: fixtureFindings === 0 ? replay.passed : 0,
    coveragePercent: cases.size === 0 ? 0 : Math.round(100 * replay.observedCaseIds.size / cases.size),
  },
  fieldObservations: summarizeFieldObservations(fieldResult, cases),
};

if (findings.length > 0) {
  if (jsonOutput) {
    console.log(JSON.stringify({ ok: false, summary, uncoveredFixtureCases, unobservedFieldCases, findings }, null, 2));
  } else {
    for (const finding of findings) console.error(`ERROR ${finding}`);
  }
  process.exit(1);
}

if (jsonOutput) {
  console.log(JSON.stringify({ ok: true, summary, uncoveredFixtureCases, unobservedFieldCases }, null, 2));
} else {
  const field = summary.fieldObservations;
  if (field.type === 'INVALID_FIELD_OBSERVATIONS') throw new Error('invalid field observations have no finding');
  console.log(
    `OK routing evals: ${summary.fixtureConsistency.passedFixtures}/${summary.routingCases} golden fixtures consistent; ${field.coveredCases}/${summary.routingCases} cases have field observations (${field.byOutcome.DRIFT} drift, ${field.incompleteProof} incomplete proof).`,
  );
}
