import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { ProfileContractError, validateWorkflowProfile } from "../validate-profile-contracts.mjs";

const repoRoot = path.resolve(import.meta.dirname, "../..");
const lifecycle = path.join(repoRoot, "tools/profile-lifecycle.mjs");

const { commitMutation, desiredImage, fileImage, installSkill, plannedSkillInstalls, renderProfile } = await import("../profile-lifecycle.mjs");

/** @param {import("node:test").TestContext} t */
function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "profile-lifecycle-test-"));
  const codexHome = path.join(root, "codex");
  const backupRoot = path.join(root, "versioned-backups");
  const bin = path.join(root, "bin");
  fs.mkdirSync(codexHome, { recursive: true });
  fs.mkdirSync(bin);
  const codex = path.join(bin, "codex");
  fs.writeFileSync(codex, `#!/usr/bin/env node
const fs = require("node:fs");
const path = require("node:path");
const home = process.env.CODEX_HOME;
const statePath = path.join(home, "fake-codex-state.json");
const callsPath = path.join(path.dirname(home), "fake-codex-calls.jsonl");
const plugins = ${JSON.stringify([
  "personal-setup",
  "api-contracts",
  "intellij-plugin-development",
  "kotlin-engineering",
  "pkl-workflows",
  "repository-knowledge",
  "skill-read-policy",
  "software-engineering",
  "engineering-excellence"
])};
const readState = () => fs.existsSync(statePath)
  ? JSON.parse(fs.readFileSync(statePath, "utf8"))
  : { marketplace: false, installed: [] };
const writeState = value => fs.writeFileSync(statePath, JSON.stringify(value));
fs.appendFileSync(callsPath, JSON.stringify(process.argv.slice(2)) + "\\n");
const args = process.argv.slice(2);
if (args.length === 1 && args[0] === "--version") {
  process.stdout.write(process.env.FAKE_CODEX_VERSION || "codex-cli 0.153.4\\n");
} else if (args.join(" ") === "plugin marketplace list --json") {
  const state = readState();
  process.stdout.write(JSON.stringify({ marketplaces: state.marketplace ? [{
    name: "slopsentral",
    marketplaceSource: { sourceType: "git", source: "https://github.com/amichne/slopsentral.git" },
  }] : [] }));
} else if (args[0] === "plugin" && args[1] === "marketplace" && args[2] === "add") {
  const state = readState();
  state.marketplace = true;
  writeState(state);
  process.stdout.write(JSON.stringify({ name: "slopsentral" }));
} else if (args[0] === "plugin" && args[1] === "list") {
  if (process.env.FAKE_INVENTORY_FAILURE) {
    process.stdout.write("private-invalid-response");
    process.exit(0);
  }
  const state = readState();
  const item = name => ({ pluginId: name + "@slopsentral", name, marketplaceName: "slopsentral",
    installed: state.installed.includes(name), enabled: state.installed.includes(name) });
  process.stdout.write(JSON.stringify({
    installed: state.installed.map(item),
    available: state.marketplace ? plugins.filter(name => !state.installed.includes(name)).map(item) : [],
  }));
} else if (args[0] === "plugin" && args[1] === "add") {
  const name = args[2].split("@", 1)[0];
  const state = readState();
  if (!state.installed.includes(name)) state.installed.push(name);
  writeState(state);
  process.stdout.write(JSON.stringify({ pluginId: args[2], installed: true }));
} else {
  process.stderr.write("unsupported fake Codex command: " + args.join(" ") + "\\n");
  process.exitCode = 2;
}
`);
  fs.chmodSync(codex, 0o755);
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return { codexHome, backupRoot, bin };
}

/** @typedef {ReturnType<typeof fixture> & { codexVersion?: string, inventoryFailure?: boolean }} Fixture */

/**
 * @param {Fixture} context
 * @param {string[]} args
 */
function run(context, ...args) {
  const { codexHome, backupRoot, bin } = context;
  const result = spawnSync(
    process.execPath,
    [lifecycle, ...args, "--codex-home", codexHome, "--backup-root", backupRoot],
    {
      cwd: repoRoot,
      encoding: "utf8",
      env: {
        ...process.env,
        CODEX_HOME: codexHome,
        PATH: `${bin}${path.delimiter}${process.env.PATH ?? ""}`,
        ...(context.codexVersion ? { FAKE_CODEX_VERSION: `${context.codexVersion}\n` } : {}),
        ...(context.inventoryFailure ? { FAKE_INVENTORY_FAILURE: "1" } : {}),
      },
    },
  );
  const output = result.stdout.trim() ? JSON.parse(result.stdout) : undefined;
  return { ...result, output };
}

/** @param {Pick<Fixture, "codexHome">} context */
function codexCalls(context) {
  const calls = path.join(path.dirname(context.codexHome), "fake-codex-calls.jsonl");
  return fs.existsSync(calls)
    ? fs.readFileSync(calls, "utf8").trim().split("\n").filter(Boolean).map(line => JSON.parse(line))
    : [];
}

test("authored profiles use executable v2 desired-state policies", () => {
  const profiles = fs.readdirSync(path.join(repoRoot, "source/profiles"))
    .filter((name) => name.endsWith(".json"));
  for (const filename of profiles) {
    const profile = JSON.parse(fs.readFileSync(path.join(repoRoot, "source/profiles", filename), "utf8"));
    assert.equal(profile.schemaVersion, 2, filename);
    assert.equal("hooks" in profile, false, filename);
    assert.deepEqual(profile.hookPolicy, { type: "HOOK_POLICY", mode: "ADVISORY" }, filename);
    assert.deepEqual(profile.reconciliation, {
      type: "PLUGIN_RECONCILIATION",
      unselected: "DISABLE_UNSELECTED",
    }, filename);
    assert.deepEqual(profile.standaloneSkills, [], filename);
  }
});

test("retired automatic activation is rejected instead of silently ignored", () => {
  const profile = JSON.parse(fs.readFileSync(
    path.join(repoRoot, "source/profiles/kotlin-repo-default.json"), "utf8",
  ));
  validateWorkflowProfile(profile);
  assert.throws(() => validateWorkflowProfile({
    ...profile,
    activation: { type: "REPOSITORY_ROOT_FILE", path: "settings.gradle.kts" },
  }), (error) => error instanceof ProfileContractError && error.validationErrors.some(
    ({ keyword, params }) => keyword === "additionalProperties" && params.additionalProperty === "activation",
  ));
});

for (const existed of [false, true]) {
  test(`saved repository-profile transactions remain reversible (existing config: ${existed})`, (t) => {
    const context = fixture(t);
    const repositoryRoot = path.join(path.dirname(context.codexHome), "repository with spaces");
    const target = path.join(repositoryRoot, ".codex/config.toml");
    fs.mkdirSync(path.dirname(target), { recursive: true });
    const original = '# User configuration\nmodel = "example"\n';
    if (existed) fs.writeFileSync(target, original, { mode: 0o640 });
    const after = `${existed ? original : ""}\n[plugins."kotlin-engineering@slopsentral"]\nenabled = true\n`;
    const transaction = commitMutation({
      backupRoot: context.backupRoot,
      operation: { type: "APPLY_REPOSITORY_PROFILE", profileName: "kotlin-repo-default", repositoryRoot },
      target,
      before: fileImage(target),
      desired: desiredImage(Buffer.from(after), 0o640),
    });

    fs.appendFileSync(target, "# Subsequent user edit\n");
    const conflict = run(context, "rollback", "--transaction", transaction.manifestPath);
    assert.equal(conflict.status, 3, conflict.stderr || conflict.stdout);
    assert.equal(fs.readFileSync(target, "utf8"), `${after}# Subsequent user edit\n`);

    fs.writeFileSync(target, after);
    const restored = run(context, "rollback", "--transaction", transaction.manifestPath);
    assert.equal(restored.status, 0, restored.stderr || restored.stdout);
    assert.equal(restored.output.type, "PROFILE_ROLLED_BACK");
    assert.equal(fs.existsSync(target), existed);
    if (existed) {
      assert.equal(fs.readFileSync(target, "utf8"), original);
      assert.equal(fs.statSync(target).mode & 0o777, 0o640);
    }
    assert.deepEqual(codexCalls(context), []);
  });
}

/** @import { StandaloneSkillState, WorkflowProfile } from "../profile-types.mts" */
/**
 * @param {string} name
 * @param {StandaloneSkillState["state"]} state
 * @returns {StandaloneSkillState}
 */
const standaloneSkill = (name, state) => ({ type: "STANDALONE_SKILL_STATE", name, state });

test("standalone skill states render stable profile-local activation", () => {
  /** @type {WorkflowProfile} */
  const authored = JSON.parse(fs.readFileSync(path.join(repoRoot, "source/profiles/local-development-default.json"), "utf8"));
  const profile = {
    ...authored,
    name: "skill-state-fixture",
    plugins: [],
    standaloneSkills: [
      standaloneSkill("technical-documentation", "PRESENT"),
      standaloneSkill("semantic-ratchet", "ABSENT"),
      standaloneSkill("git-change-flow", "PRESERVE"),
    ],
  };

  const rendered = renderProfile(profile, [], "/tmp/codex-home").toString("utf8");

  assert.match(rendered, /\[\[skills\.config\]\]\npath = "\/tmp\/codex-home\/skills\/technical-documentation\/SKILL\.md"\nenabled = true/u);
  assert.match(rendered, /\[\[skills\.config\]\]\npath = "\/tmp\/codex-home\/skills\/semantic-ratchet\/SKILL\.md"\nenabled = false/u);
  assert.doesNotMatch(rendered, /git-change-flow/u);
});

// xchg writes the `agents/openai.yaml` of `kotlin-review`, so its installed files differ from its source.
for (const name of ["technical-documentation", "kotlin-review"]) test(`standalone PRESENT installs ${name} idempotently and conflicting content fails closed`, (t) => {
  const root = temporaryDirectory(t, "standalone-profile-skill-");
  const codexHome = path.join(root, "codex");
  fs.mkdirSync(codexHome);
  const profile = {
    standaloneSkills: [standaloneSkill(name, "PRESENT")],
  };
  const skills = new Map([[name, { path: `skills/${name}` }]]);

  const planned = plannedSkillInstalls(profile, skills, codexHome);
  assert.deepEqual(planned, [{
    type: "SKILL_INSTALL_PLANNED",
    name,
    destination: path.join(codexHome, "skills", name),
  }]);

  installSkill({ codexHome }, name);
  assert.deepEqual(plannedSkillInstalls(profile, skills, codexHome), []);

  fs.appendFileSync(path.join(codexHome, "skills", name, "SKILL.md"), "\nchanged\n");
  assert.throws(
    () => plannedSkillInstalls(profile, skills, codexHome),
    (/** @type {{ reason?: { type: string } }} */ error) => error.reason?.type === "SKILL_CONTENT_MISMATCH",
  );
});

/**
 * @param {import("node:test").TestContext} t
 * @param {string} prefix
 */
function temporaryDirectory(t, prefix) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  return directory;
}

test("plan and apply reconcile the marketplace and selected plugins", (t) => {
  const context = fixture(t);

  const planned = run(context, "plan", "--profile", "local-development-default");

  assert.equal(planned.status, 0, diagnostic(planned));
  /** @type {{ type: string, pluginId?: string }[]} */
  const operations = planned.output.operations;
  assert.deepEqual(operations.map(({ type }) => type), [
    "MARKETPLACE_ADD_PLANNED",
    "PLUGIN_INSTALL_PLANNED",
    "FILE_CREATE_PLANNED",
  ]);
  assert.deepEqual(operations.slice(1, 2).map(({ pluginId }) => pluginId), [
    "software-engineering@slopsentral",
  ]);
  assert.deepEqual(codexCalls(context), [
    ["--version"],
    ["plugin", "marketplace", "list", "--json"],
  ]);

  const applied = run(context, "apply", "--profile", "local-development-default");

  assert.equal(applied.status, 0, diagnostic(applied));
  assert.equal(applied.output.type, "PROFILE_APPLIED");
  assert.equal(applied.output.hookReview.type, "HOOK_REVIEW_REQUIRED");
  assert.deepEqual(applied.output.hookReview.hooks,
    ["agent-conduct-context", "generated-edit-guard", "skill-route"]);
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(context.codexHome, "fake-codex-state.json"), "utf8")), {
    marketplace: true,
    installed: ["software-engineering"],
  });
  const generated = fs.readFileSync(
    path.join(context.codexHome, "local-development-default.config.toml"),
    "utf8",
  );
  assert.match(generated, /\[plugins\."software-engineering@slopsentral"\]\nenabled = true/);
  assert.match(generated, /\[plugins\."developer-tooling@slopsentral"\]\nenabled = false/);
});

test("profile operations fail closed on unsupported Codex versions", (t) => {
  const context = { ...fixture(t), codexVersion: "codex-cli 0.133.9" };

  const planned = run(context, "plan", "--profile", "local-development-default");

  assert.equal(planned.status, 2, diagnostic(planned));
  assert.deepEqual(planned.output, {
    type: "UNSUPPORTED_CODEX_VERSION",
    schemaVersion: 1,
    actual: "codex-cli 0.133.9",
    required: ">=0.134.0",
  });
  assert.deepEqual(codexCalls(context), [["--version"]]);
});

test("installed inventory is scoped to Slopsentral and preserves structured observation evidence", (t) => {
  const context = fixture(t);
  fs.writeFileSync(path.join(context.codexHome, "fake-codex-state.json"), JSON.stringify({
    marketplace: true, installed: ["software-engineering"],
  }));
  const planned = run(context, "plan", "--profile", "local-development-default");
  assert.equal(planned.status, 0, diagnostic(planned));
  assert.deepEqual(codexCalls(context).at(-1), ["plugin", "list", "--marketplace", "slopsentral", "--json"]);
  assert.deepEqual(planned.output.inventoryObservation, {
    type: "PLUGIN_INVENTORY_OBSERVED", stage: "PLUGIN_INVENTORY", marketplaceName: "slopsentral", installedCount: 1,
  });
});

test("malformed inventory fails with bounded stage evidence before profile writes", (t) => {
  const context = { ...fixture(t), inventoryFailure: true };
  fs.writeFileSync(path.join(context.codexHome, "fake-codex-state.json"), JSON.stringify({ marketplace: true, installed: [] }));
  const applied = run(context, "apply", "--profile", "local-development-default");
  assert.equal(applied.status, 1, diagnostic(applied));
  assert.deepEqual(applied.output, {
    type: "PLUGIN_INVENTORY_FAILED", stage: "PLUGIN_INVENTORY", marketplaceName: "slopsentral", reason: "INVALID_JSON",
  });
  assert.doesNotMatch(applied.stdout, /private-invalid-response/u);
  assert.equal(fs.existsSync(path.join(context.codexHome, "local-development-default.config.toml")), false);
});

/** @param {{ stderr: string, stdout: string, error?: Error | undefined }} result */
function diagnostic(result) {
  return result.stderr || result.stdout || result.error?.message || "command failed without diagnostics";
}

test("apply backs up replaced user content and rollback is itself reversible", (t) => {
  const context = fixture(t);
  const target = path.join(context.codexHome, "local-development-default.config.toml");
  const original = "# personal profile\nmodel = \"gpt-5.6-terra\"\n";
  fs.writeFileSync(target, original);
  fs.chmodSync(target, 0o640);

  const applied = run(context, "apply", "--profile", "local-development-default", "--replace-existing");

  assert.equal(applied.status, 0, diagnostic(applied));
  assert.equal(applied.output.type, "PROFILE_APPLIED");
  assert.notEqual(fs.readFileSync(target, "utf8"), original);
  assert.equal(applied.output.transaction.type, "COMMITTED_TRANSACTION");
  const applyTransaction = applied.output.transaction.manifestPath;
  const applyManifest = JSON.parse(fs.readFileSync(applyTransaction, "utf8"));
  const applyChange = applyManifest.changes[0];
  assert.equal(applyChange.type, "FILE_REPLACED");
  assert.equal(
    fs.readFileSync(path.join(path.dirname(applyTransaction), applyChange.before.backupPath), "utf8"),
    original,
  );
  const generated = fs.readFileSync(target, "utf8");

  const rolledBack = run(context, "rollback", "--transaction", applyTransaction);

  assert.equal(rolledBack.status, 0, diagnostic(rolledBack));
  assert.equal(rolledBack.output.type, "PROFILE_ROLLED_BACK");
  assert.equal(fs.readFileSync(target, "utf8"), original);
  assert.equal(fs.statSync(target).mode & 0o777, 0o640);
  assert.equal(rolledBack.output.transaction.type, "COMMITTED_TRANSACTION");
  const rollbackManifest = JSON.parse(
    fs.readFileSync(rolledBack.output.transaction.manifestPath, "utf8"),
  );
  assert.equal(rollbackManifest.operation.type, "ROLLBACK_PROFILE");
  assert.equal(rollbackManifest.operation.reversesTransactionId, applyManifest.id);
  assert.equal(rollbackManifest.changes[0].type, "FILE_REPLACED");
  assert.equal(
    fs.readFileSync(
      path.join(path.dirname(rolledBack.output.transaction.manifestPath), rollbackManifest.changes[0].before.backupPath),
      "utf8",
    ),
    generated,
  );
});

test("rollback refuses to overwrite content changed after apply", (t) => {
  const context = fixture(t);
  const applied = run(context, "apply", "--profile", "documentation-default");
  assert.equal(applied.status, 0, diagnostic(applied));
  const target = path.join(context.codexHome, "documentation-default.config.toml");
  fs.appendFileSync(target, "\n# user changed this later\n");

  const rolledBack = run(context, "rollback", "--transaction", applied.output.transaction.manifestPath);

  assert.equal(rolledBack.status, 3, diagnostic(rolledBack));
  assert.equal(rolledBack.output.type, "PROFILE_CONFLICT");
  assert.equal(rolledBack.output.reason.type, "CURRENT_CONTENT_MISMATCH");
  assert.match(fs.readFileSync(target, "utf8"), /user changed this later/);
});

test("applying an unchanged managed profile is a no-op without a new transaction", (t) => {
  const context = fixture(t);
  const first = run(context, "apply", "--profile", "agent-authoring-default");
  assert.equal(first.status, 0, diagnostic(first));
  const manifestsBefore = fs.readdirSync(context.backupRoot, { recursive: true, encoding: "utf8" })
    .filter((entry) => entry.endsWith("manifest.json"));

  const second = run(context, "apply", "--profile", "agent-authoring-default");

  assert.equal(second.status, 0, diagnostic(second));
  assert.equal(second.output.type, "PROFILE_UP_TO_DATE");
  const manifestsAfter = fs.readdirSync(context.backupRoot, { recursive: true, encoding: "utf8" })
    .filter((entry) => entry.endsWith("manifest.json"));
  assert.deepEqual(manifestsAfter, manifestsBefore);
});

test("apply reports repaired external drift even when the overlay is unchanged", (t) => {
  const context = fixture(t);
  const first = run(context, "apply", "--profile", "local-development-default");
  assert.equal(first.status, 0, diagnostic(first));
  const statePath = path.join(context.codexHome, "fake-codex-state.json");
  /** @type {{ installed: string[] }} */
  const state = JSON.parse(fs.readFileSync(statePath, "utf8"));
  state.installed = state.installed.filter((name) => name !== "software-engineering");
  fs.writeFileSync(statePath, JSON.stringify(state));

  const repaired = run(context, "apply", "--profile", "local-development-default");

  assert.equal(repaired.status, 0, diagnostic(repaired));
  assert.equal(repaired.output.type, "PROFILE_APPLIED");
  assert.equal("transaction" in repaired.output, false);
  /** @type {{ type: string }[]} */
  const operations = repaired.output.operations;
  assert.deepEqual(operations.map(({ type }) => type), [
    "PLUGIN_INSTALL_PLANNED",
    "FILE_UNCHANGED",
  ]);
  assert.ok(JSON.parse(fs.readFileSync(statePath, "utf8")).installed.includes("software-engineering"));
});

test("Codex-owned hook trust remains stable across status and apply", (t) => {
  const context = fixture(t);
  const first = run(context, "apply", "--profile", "kotlin-repo-default");
  assert.equal(first.status, 0, diagnostic(first));
  const target = path.join(context.codexHome, "kotlin-repo-default.config.toml");
  const hookState = [
    "",
    "[hooks.state]",
    "",
    "[hooks.state.\"software-engineering@slopsentral:hooks/agent-conduct-context.hooks.json:session_start:0:0\"]",
    "enabled = true",
    "trusted_hash = \"sha256:fixture\"",
    "",
  ].join("\n");
  fs.appendFileSync(target, hookState);

  const observed = run(context, "status", "--profile", "kotlin-repo-default");
  const reapplied = run(context, "apply", "--profile", "kotlin-repo-default");

  assert.equal(observed.status, 0, diagnostic(observed));
  assert.equal(observed.output.type, "PROFILE_UP_TO_DATE");
  assert.equal(reapplied.status, 0, diagnostic(reapplied));
  assert.equal(reapplied.output.type, "PROFILE_UP_TO_DATE");
  assert.match(fs.readFileSync(target, "utf8"), /trusted_hash = "sha256:fixture"/u);
});

test("apply refuses to replace unmanaged content without explicit adoption", (t) => {
  const context = fixture(t);
  const target = path.join(context.codexHome, "kotlin-repo-default.config.toml");
  fs.writeFileSync(target, "# user-owned\n");

  const applied = run(context, "apply", "--profile", "kotlin-repo-default");

  assert.equal(applied.status, 3, diagnostic(applied));
  assert.equal(applied.output.type, "PROFILE_CONFLICT");
  assert.equal(applied.output.reason.type, "UNMANAGED_TARGET");
  assert.equal(fs.readFileSync(target, "utf8"), "# user-owned\n");
  assert.equal(fs.existsSync(context.backupRoot), false);
});

test("rolling back a created file records its bytes and can itself be reversed", (t) => {
  const context = fixture(t);
  const target = path.join(context.codexHome, "intellij-plugin-default.config.toml");
  const applied = run(context, "apply", "--profile", "intellij-plugin-default");
  assert.equal(applied.status, 0, diagnostic(applied));
  const generated = fs.readFileSync(target);

  const removed = run(context, "rollback", "--transaction", applied.output.transaction.manifestPath);
  assert.equal(removed.status, 0, diagnostic(removed));
  assert.equal(fs.existsSync(target), false);
  const removalManifest = JSON.parse(fs.readFileSync(removed.output.transaction.manifestPath, "utf8"));
  assert.equal(removalManifest.changes[0].type, "FILE_REMOVED");
  assert.deepEqual(
    fs.readFileSync(
      path.join(path.dirname(removed.output.transaction.manifestPath), removalManifest.changes[0].before.backupPath),
    ),
    generated,
  );

  const restored = run(context, "rollback", "--transaction", removed.output.transaction.manifestPath);
  assert.equal(restored.status, 0, diagnostic(restored));
  assert.deepEqual(fs.readFileSync(target), generated);
});

test("plan and status are read-only", (t) => {
  const context = fixture(t);
  const planned = run(context, "plan", "--profile", "documentation-default");
  assert.equal(planned.status, 0, diagnostic(planned));
  assert.equal(planned.output.type, "PROFILE_PLAN");
  assert.equal(planned.output.mutation.type, "FILE_CREATE_PLANNED");
  assert.equal(fs.existsSync(context.backupRoot), false);
  assert.equal(fs.readdirSync(context.codexHome).length, 0);

  const observed = run(context, "status", "--profile", "documentation-default");
  assert.equal(observed.status, 0, diagnostic(observed));
  assert.equal(observed.output.type, "PROFILE_CHANGES_REQUIRED");
  assert.equal(fs.existsSync(context.backupRoot), false);
  assert.equal(fs.readdirSync(context.codexHome).length, 0);
});

test("rollback accepts manifests only from the configured backup root", (t) => {
  const context = fixture(t);
  const applied = run(context, "apply", "--profile", "documentation-default");
  assert.equal(applied.status, 0, diagnostic(applied));
  const otherRoot = path.join(path.dirname(context.backupRoot), "other-backups");

  const rolledBack = run(
    { ...context, backupRoot: otherRoot },
    "rollback",
    "--transaction",
    applied.output.transaction.manifestPath,
  );

  assert.equal(rolledBack.status, 2, diagnostic(rolledBack));
  assert.equal(rolledBack.output.type, "PROFILE_INVALID_REQUEST");
});

test("rollback recovers a prepared transaction left after its atomic target write", (t) => {
  const context = fixture(t);
  const applied = run(context, "apply", "--profile", "local-development-default");
  assert.equal(applied.status, 0, diagnostic(applied));
  const manifestPath = applied.output.transaction.manifestPath;
  const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
  fs.writeFileSync(
    manifestPath,
    `${JSON.stringify({ ...manifest, lifecycle: { type: "PREPARED_TRANSACTION" } }, null, 2)}\n`,
  );

  const rolledBack = run(context, "rollback", "--transaction", manifestPath);

  assert.equal(rolledBack.status, 0, diagnostic(rolledBack));
  assert.equal(rolledBack.output.type, "PROFILE_ROLLED_BACK");
  assert.equal(
    JSON.parse(fs.readFileSync(manifestPath, "utf8")).lifecycle.type,
    "COMMITTED_TRANSACTION",
  );
  assert.equal(
    fs.existsSync(path.join(context.codexHome, "local-development-default.config.toml")),
    false,
  );
});

test("apply refuses to follow a user-content symlink", (t) => {
  const context = fixture(t);
  const realFile = path.join(path.dirname(context.codexHome), "personal.config.toml");
  const target = path.join(context.codexHome, "documentation-default.config.toml");
  fs.writeFileSync(realFile, "# keep me\n");
  fs.symlinkSync(realFile, target);

  const applied = run(context, "apply", "--profile", "documentation-default", "--replace-existing");

  assert.equal(applied.status, 3, diagnostic(applied));
  assert.equal(applied.output.reason.type, "TARGET_NOT_REGULAR_FILE");
  assert.equal(fs.readFileSync(realFile, "utf8"), "# keep me\n");
  assert.equal(fs.lstatSync(target).isSymbolicLink(), true);
  assert.equal(fs.existsSync(context.backupRoot), false);
});
