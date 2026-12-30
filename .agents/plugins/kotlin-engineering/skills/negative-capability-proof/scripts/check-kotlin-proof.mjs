#!/usr/bin/env node
import assert from 'node:assert/strict';
import { execFile, spawnSync } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const assets = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../assets/kotlin');

/**
 * @param {string} command
 * @param {string[]} args
 * @param {{ cwd?: string }} [options]
 */
function run(command, args, options = {}) {
  const result = spawnSync(command, args, { encoding: 'utf8', timeout: 90_000, ...options });
  assert.ifError(result.error);
  assert.equal(result.signal, null, `${command} terminated: ${result.signal}`);
  return result;
}

// Resolve with the exit status, so that a compiler rejection is a result and not an exception.
/**
 * @param {string} command
 * @param {string[]} args
 * @returns {Promise<{ status: number, stdout: string, stderr: string }>}
 */
function runAsync(command, args) {
  return new Promise((resolve, reject) => {
    execFile(command, args, { encoding: 'utf8', timeout: 90_000 }, (error, stdout, stderr) => {
      if (!error) resolve({ status: 0, stdout, stderr });
      else if (error.killed || typeof error.code !== 'number') reject(error);
      else resolve({ status: error.code, stdout, stderr });
    });
  });
}

/** @param {string} command */
function commandPath(command) {
  const result = run('sh', ['-c', 'command -v "$1"', 'sh', command]);
  assert.equal(result.status, 0, `Required command unavailable: ${command}`);
  const resolved = result.stdout.trim();
  assert.ok(path.isAbsolute(resolved), `Expected an executable path for ${command}: ${resolved}`);
  return resolved;
}

/** @param {string} directory */
async function checkKotlin(directory) {
  const compiler = commandPath('kotlinc');
  const java = commandPath('java');
  const version = run(compiler, ['-version']);
  assert.equal(version.status, 0, version.stderr);
  const identity = (version.stdout + version.stderr).match(/kotlinc-jvm [^\n]+/u);
  assert.ok(identity, 'Compiler identity must be available');
  const library = path.join(directory, 'domain.jar');
  const compiled = run(compiler, [path.join(assets, 'ArtifactProof.kt'),
    path.join(assets, 'ArtifactOutputAdapters.kt'), '-d', library]);
  assert.equal(compiled.status, 0, compiled.stderr);
  /** @type {[string, RegExp[]][]} */
  const forbidden = [
    ['ForgeVerified.kt', [/cannot access/u, /private/u, /VerifiedArtifact/u]],
    ['ForgeMismatch.kt', [/interface/u, /does not have constructors/u, /ChecksumMismatch/u]],
    ['PublishUnverified.kt', [/type mismatch/u, /UnverifiedArtifact/u, /VerifiedArtifact/u]],
    ['ForgetFailure.kt', [/when/u, /must be exhaustive/u, /\bis Mismatch\b/u]],
  ];
  const legalJar = path.join(directory, 'legal.jar');
  // Each compilation reads the same finished library and writes its own output, so they run side by side.
  const compileLegal = runAsync(compiler, [path.join(assets, 'Legal.kt'), '-classpath', library, '-include-runtime', '-d', legalJar]);
  const [legal, ...rejections] = await Promise.all([compileLegal, ...forbidden.map(([fixture]) =>
    runAsync(compiler, [path.join(assets, fixture), '-classpath', library, '-d', path.join(directory, `${fixture}.jar`)]))]);
  assert.equal(legal.status, 0, legal.stderr);
  const executed = run(java, ['-classpath', `${legalJar}${path.delimiter}${library}`, 'proof.consumer.LegalKt']);
  assert.equal(executed.status, 0, executed.stderr);
  assert.equal(executed.stdout.trim(), 'KOTLIN_PROOFS_OK', 'Legal-path assertions must execute');
  for (const [index, [fixture, diagnostics]] of forbidden.entries()) {
    const result = rejections[index];
    assert.ok(result, `${fixture}: no compilation result`);
    assert.equal(result.status, 1, `${fixture}: expected a compilation rejection, got ${result.stderr}`);
    assert.ok(result.stderr.includes(fixture), `${fixture}: diagnostic must name the fixture`);
    for (const diagnostic of diagnostics) assert.match(result.stderr, diagnostic, fixture);
  }
  return { type: 'KOTLIN_PROOF_CHECKED', legal_programs: 1, compile_rejections: forbidden.length, compiler: identity[0] };
}

assert.equal(process.argv.length, 2, 'Usage: node check-kotlin-proof.mjs');
const directory = mkdtempSync(path.join(tmpdir(), 'kotlin-proof-'));
try {
  console.log(JSON.stringify(await checkKotlin(directory)));
} finally {
  rmSync(directory, { recursive: true, force: true });
}
