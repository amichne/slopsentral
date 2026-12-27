#!/usr/bin/env node
import crypto from "node:crypto";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import { auditProfileComposition, loadCatalog, pluginClosure } from "./catalog.mjs";
import {
  ProfileContractError,
  validateProfileTransaction,
  validateWorkflowProfile,
} from "./validate-profile-contracts.mjs";

/** @import { Reference, SourceLocation } from "./source-types.mts" */
/**
 * @import { FileAbsent, FileChange, FileContent, ProfileOperation, ProfileTransaction,
 *   StoredFileContent, WorkflowProfile } from "./profile-types.mts"
 */
/** @typedef {FileAbsent | (FileContent & { content: Buffer })} FileImage */
/**
 * @typedef {object} Options
 * @property {string} codexHome
 * @property {string} backupRoot
 * @property {string} [profile]
 * @property {string} [transaction]
 * @property {string} [codexBin]
 * @property {number} [commandTimeoutMs]
 * @property {boolean} [replaceExisting]
 */
/** @typedef {"plan" | "apply" | "status" | "rollback"} Command */
/** @typedef {ReturnType<typeof parseWorkflowProfile>} Profile */
/** @typedef {Exclude<ReturnType<typeof observeCodex>, { type: "PLUGIN_INVENTORY_FAILED" }>} Observation */
/** @typedef {{ type: "SKILL_INSTALL_PLANNED", name: string, destination: string }} SkillInstall */
/**
 * @typedef {SkillInstall
 *   | { type: "MARKETPLACE_ADD_PLANNED", name: string, repository: string, ref: string }
 *   | { type: "PLUGIN_INSTALL_PLANNED", pluginId: string }
 *   | { type: "PLUGIN_REMOVE_PLANNED", pluginId: string }
 *   | { type: "FILE_UNCHANGED" | "FILE_CREATE_PLANNED" | "FILE_REPLACE_PLANNED", target: string }} PlannedOperation
 */

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const managedMarker = "# slopsentral-managed-profile:";
const codexOutputLimitBytes = 32 * 1024 * 1024;

/** @param {Buffer} content */
function sha256(content) {
  return `sha256:${crypto.createHash("sha256").update(content).digest("hex")}`;
}

/** @param {unknown} error */
function messageOf(error) {
  return error instanceof Error ? error.message : String(error);
}

/** @param {unknown} error */
function isMissingFile(error) {
  return error instanceof Error && "code" in error && error.code === "ENOENT";
}

/**
 * @param {Iterable<string>} values
 * @returns {string[]}
 */
function ordered(values) {
  return [...values].sort((left, right) => left.localeCompare(right, "en"));
}

/** @param {string} file */
function readJson(file) {
  return JSON.parse(fs.readFileSync(file, "utf8"));
}

/**
 * @param {object} value
 * @param {readonly string[]} expected
 * @param {string} label
 */
function assertExactKeys(value, expected, label) {
  const unexpected = Object.keys(value).filter((key) => !expected.includes(key));
  if (unexpected.length > 0) throw new UsageError(`${label} has unsupported fields: ${unexpected.join(", ")}`);
}

/**
 * @param {WorkflowProfile} value
 * @param {string} expectedName
 */
function parseWorkflowProfile(value, expectedName) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new UsageError(`profile ${expectedName} must be an object`);
  }
  assertExactKeys(
    value,
    [
      "type",
      "schemaVersion",
      "name",
      "description",
      "marketplaces",
      "plugins",
      "standaloneSkills",
      "hookPolicy",
      "reconciliation",
      "validation",
    ],
    `profile ${expectedName}`,
  );
  if (value.type !== "WORKFLOW_PROFILE" || value.schemaVersion !== 2 || value.name !== expectedName) {
    throw new UsageError(`profile ${expectedName} has an invalid identity`);
  }
  if (!Array.isArray(value.plugins) || value.plugins.some((name) => typeof name !== "string" || !name)) {
    throw new UsageError(`profile ${expectedName}.plugins must contain names`);
  }
  if (new Set(value.plugins).size !== value.plugins.length) {
    throw new UsageError(`profile ${expectedName}.plugins contains duplicates`);
  }
  if (new Set(value.standaloneSkills.map(({ name }) => name)).size !== value.standaloneSkills.length) {
    throw new UsageError(`profile ${expectedName}.standaloneSkills contains duplicate names`);
  }
  return Object.freeze({
    name: value.name,
    marketplaces: Object.freeze(/** @type {const} */ ([Object.freeze({ ...value.marketplaces[0] })])),
    plugins: Object.freeze([...value.plugins]),
    standaloneSkills: Object.freeze(value.standaloneSkills.map((skill) => Object.freeze({ ...skill }))),
    hookPolicy: Object.freeze({ ...value.hookPolicy }),
    reconciliation: Object.freeze({ ...value.reconciliation }),
  });
}

/** @param {string} profileName */
function loadInputs(profileName) {
  if (!/^[a-z0-9]+(?:-[a-z0-9]+)*$/u.test(profileName)) {
    throw new UsageError("profile name must be kebab-case");
  }
  const profilePath = path.join(repoRoot, "source/profiles", `${profileName}.json`);
  if (!fs.existsSync(profilePath)) throw new UsageError(`unknown profile: ${profileName}`);
  const rawProfile = readJson(profilePath);
  const validProfile = validateWorkflowProfile(rawProfile, path.relative(repoRoot, profilePath));
  const profile = parseWorkflowProfile(validProfile, profileName);
  /** @type {{ plugins?: { name: string }[], skills?: Reference[] }} */
  const marketplace = readJson(path.join(repoRoot, "source/adaptable.marketplace.json"));
  const available = ordered((marketplace.plugins ?? []).map((entry) => entry.name));
  const unknown = profile.plugins.filter((name) => !available.includes(name));
  if (unknown.length > 0) throw new UsageError(`profile references unknown plugins: ${unknown.join(", ")}`);
  const availableSkills = new Set((marketplace.skills ?? []).map((entry) => entry.name));
  const unknownSkills = profile.standaloneSkills.filter(({ name }) => !availableSkills.has(name));
  if (unknownSkills.length > 0) {
    throw new UsageError(`profile references unknown standalone skills: ${unknownSkills.map(({ name }) => name).join(", ")}`);
  }
  const skills = new Map((marketplace.skills ?? []).map((entry) => [entry.name, Object.freeze({ ...entry })]));
  const catalog = loadCatalog(repoRoot);
  const compositionFindings = auditProfileComposition(catalog, validProfile);
  if (compositionFindings.length) throw new UsageError(compositionFindings.join("; "));
  const hooks = ordered(new Set(catalog.plugins.filter(plugin => profile.plugins.includes(plugin.name))
    .flatMap(plugin => [...pluginClosure(catalog, plugin).refs.values()]
      .filter(ref => ref.type === "HOOK").map(ref => ref.name))));
  return { profile, available, skills, hooks };
}

/** @param {Pick<Options, "codexHome">} options */
function codexEnvironment(options) {
  return { ...process.env, CODEX_HOME: options.codexHome };
}

/**
 * @param {Options} options
 * @param {string[]} args
 */
function invokeCodex(options, args) {
  return spawnSync(options.codexBin ?? "codex", args, {
    cwd: repoRoot,
    encoding: "utf8",
    env: codexEnvironment(options),
    maxBuffer: codexOutputLimitBytes,
    ...(options.commandTimeoutMs === undefined ? {} : { timeout: options.commandTimeoutMs }),
  });
}

/**
 * @param {Options} options
 * @param {string[]} args
 */
function runCodex(options, args) {
  const result = invokeCodex(options, args);
  if (result.error) throw new Error(`could not run Codex CLI: ${result.error.message}`);
  if (result.status !== 0) {
    const detail = result.stderr.trim() || result.stdout.trim() || `exit ${result.status}`;
    throw new Error(`Codex CLI ${args.join(" ")} failed: ${detail}`);
  }
  return result.stdout.trim();
}

/**
 * @param {Options} options
 * @param {string[]} args
 */
function runCodexJson(options, args) {
  const output = runCodex(options, args);
  try {
    return JSON.parse(output);
  } catch (error) {
    throw new Error(`Codex CLI ${args.join(" ")} returned invalid JSON: ${messageOf(error)}`);
  }
}

/**
 * @param {Options} options
 * @param {string} marketplaceName
 */
function observePluginInventory(options, marketplaceName) {
  const evidence = { stage: "PLUGIN_INVENTORY", marketplaceName };
  /** @param {string} reason */
  const failed = (reason) =>
    Object.freeze({ type: /** @type {const} */ ("PLUGIN_INVENTORY_FAILED"), ...evidence, reason });
  const result = invokeCodex(options, ["plugin", "list", "--marketplace", marketplaceName, "--json"]);
  if (result.error) {
    return failed("code" in result.error && result.error.code === "ETIMEDOUT" ? "TIMED_OUT" : "SPAWN_FAILED");
  }
  if (result.status !== 0) return failed("COMMAND_FAILED");
  let value;
  try {
    value = JSON.parse(result.stdout);
  } catch {
    return failed("INVALID_JSON");
  }
  if (!value || !Array.isArray(value.installed) || !value.installed.every(isInstalledPlugin)) {
    return failed("INVALID_RESPONSE");
  }
  /** @type {InstalledPlugin[]} */
  const plugins = value.installed;
  if (plugins.some(plugin => plugin.marketplaceName !== marketplaceName)) return failed("SCOPE_MISMATCH");
  const names = Object.freeze(ordered(new Set(plugins.map(plugin => plugin.name))));
  return Object.freeze({
    type: /** @type {const} */ ("VALIDATED_PLUGIN_INVENTORY"), names,
    observation: Object.freeze({ type: "PLUGIN_INVENTORY_OBSERVED", ...evidence, installedCount: names.length }),
  });
}

/** @typedef {{ name: string, marketplaceName: string, installed: true }} InstalledPlugin */
/**
 * @param {any} plugin
 * @returns {plugin is InstalledPlugin}
 */
function isInstalledPlugin(plugin) {
  return Boolean(plugin) && typeof plugin.name === "string" && plugin.name !== "" &&
    typeof plugin.marketplaceName === "string" && plugin.installed === true;
}

/** @param {Options} options */
function assertSupportedCodex(options) {
  const output = runCodex(options, ["--version"]);
  const match = /codex-cli\s+(\d+)\.(\d+)\.(\d+)/u.exec(output);
  if (!match) throw new Error(`Codex CLI returned an unrecognized version: ${output}`);
  if (Number(match[1]) === 0 && Number(match[2]) < 134) throw new UnsupportedCodexError(output, ">=0.134.0");
  return output;
}

/** @param {Profile["marketplaces"][0]} marketplace */
function gitMarketplaceSource(marketplace) {
  const [, owner, repository, ref] =
    /^https:\/\/github\.com\/([^/]+)\/([^/]+)\/tree\/(.+)$/u.exec(marketplace.source) ?? [];
  if (!owner || !repository || !ref) {
    throw new UsageError(`profile marketplace ${marketplace.name} has an unsupported source`);
  }
  return Object.freeze({ repository: `https://github.com/${owner}/${repository}.git`, ref });
}

/**
 * @param {Options} options
 * @param {Profile} profile
 */
function observeCodex(options, profile) {
  const version = assertSupportedCodex(options);
  const declaredMarketplace = profile.marketplaces[0];
  const source = gitMarketplaceSource(declaredMarketplace);
  /** @type {{ marketplaces?: { name: string, marketplaceSource?: { source?: string } }[] }} */
  const marketplaceResult = runCodexJson(options, ["plugin", "marketplace", "list", "--json"]);
  const marketplace = (marketplaceResult.marketplaces ?? []).find(({ name }) => name === declaredMarketplace.name);
  if (marketplace && marketplace.marketplaceSource?.source !== source.repository) {
    throw new ConflictError(options.codexHome, {
      type: "MARKETPLACE_SOURCE_MISMATCH",
      marketplace: declaredMarketplace.name,
      expected: source.repository,
      actual: marketplace.marketplaceSource?.source ?? null,
    });
  }
  /** @type {Readonly<{ type: string, stage: string, marketplaceName: string, installedCount?: number }>} */
  let inventoryObservation = Object.freeze({
    type: "PLUGIN_INVENTORY_NOT_CONFIGURED", stage: "PLUGIN_INVENTORY", marketplaceName: declaredMarketplace.name,
  });
  /** @type {Set<string>} */
  let installed = new Set();
  if (marketplace) {
    const inventory = observePluginInventory(options, declaredMarketplace.name);
    if (inventory.type === "PLUGIN_INVENTORY_FAILED") return inventory;
    installed = new Set(inventory.names);
    inventoryObservation = inventory.observation;
  }
  return Object.freeze({
    type: /** @type {const} */ ("CODEX_OBSERVED"), version, marketplace: Boolean(marketplace), installed, source, inventoryObservation });
}

/** @param {string} value */
function quoteTomlKey(value) {
  return JSON.stringify(value);
}

/**
 * @param {Profile} profile
 * @param {string[]} available
 * @param {string} codexHome
 */
function renderProfile(profile, available, codexHome) {
  const selected = new Set(profile.plugins);
  const marketplaceName = profile.marketplaces[0].name;
  const lines = [
    `${managedMarker} ${profile.name}`,
    `# source-sha256: ${sha256(Buffer.from(JSON.stringify({ profile, available })))}`,
    "# Generated from source/profiles; change the source profile and re-apply.",
    "",
  ];
  const rendered = profile.reconciliation.unselected === "PRESERVE" ? ordered(selected) : available;
  for (const plugin of rendered) {
    lines.push(`[plugins.${quoteTomlKey(`${plugin}@${marketplaceName}`)}]`);
    lines.push(`enabled = ${selected.has(plugin) ? "true" : "false"}`);
    lines.push("");
  }
  const configuredSkills = ordered(
    profile.standaloneSkills.filter(({ state }) => state !== "PRESERVE").map(({ name }) => name),
  );
  const skillStates = new Map(profile.standaloneSkills.map((skill) => [skill.name, skill.state]));
  for (const skill of configuredSkills) {
    lines.push("[[skills.config]]");
    lines.push(`path = ${JSON.stringify(path.join(codexHome, "skills", skill, "SKILL.md"))}`);
    lines.push(`enabled = ${skillStates.get(skill) === "PRESENT" ? "true" : "false"}`);
    lines.push("");
  }
  return Buffer.from(lines.join("\n"));
}

/** @param {string} root */
function directoryFingerprint(root) {
  /** @type {({ type: "DIRECTORY", path: string } | { type: "FILE", path: string, mode: number, sha256: string })[]} */
  const entries = [];
  /** @type {(directory: string, relativeDirectory?: string) => void} */
  const visit = (directory, relativeDirectory = "") => {
    const children = fs.readdirSync(directory, { withFileTypes: true })
      .sort((left, right) => left.name.localeCompare(right.name, "en"));
    for (const child of children) {
      const relative = path.join(relativeDirectory, child.name);
      const absolute = path.join(directory, child.name);
      if (child.isSymbolicLink()) throw new ConflictError(absolute, { type: "SKILL_SYMLINK_UNSUPPORTED" });
      if (child.isDirectory()) {
        entries.push({ type: "DIRECTORY", path: relative });
        visit(absolute, relative);
      } else if (child.isFile()) {
        const stat = fs.statSync(absolute);
        entries.push({
          type: "FILE",
          path: relative,
          mode: stat.mode & 0o777,
          sha256: sha256(fs.readFileSync(absolute)),
        });
      } else {
        throw new ConflictError(absolute, { type: "SKILL_ENTRY_UNSUPPORTED" });
      }
    }
  };
  visit(root);
  return sha256(Buffer.from(JSON.stringify(entries)));
}

/**
 * @param {Pick<Profile, "standaloneSkills">} profile
 * @param {ReadonlyMap<string, { path: string }>} skills
 * @param {string} codexHome
 */
function plannedSkillInstalls(profile, skills, codexHome) {
  /** @type {SkillInstall[]} */
  const operations = [];
  for (const desired of profile.standaloneSkills.filter(({ state }) => state === "PRESENT")) {
    const skill = skills.get(desired.name);
    if (!skill) throw new UsageError(`unknown standalone skill: ${desired.name}`);
    const source = path.join(repoRoot, "source", skill.path);
    const destination = path.join(codexHome, "skills", desired.name);
    if (!fs.existsSync(path.join(source, "SKILL.md"))) {
      throw new UsageError(`standalone skill source is incomplete: ${desired.name}`);
    }
    let target;
    try {
      target = fs.lstatSync(destination);
    } catch (error) {
      if (isMissingFile(error)) {
        operations.push({ type: "SKILL_INSTALL_PLANNED", name: desired.name, destination });
        continue;
      }
      throw error;
    }
    if (!target.isDirectory() || target.isSymbolicLink()) {
      throw new ConflictError(destination, { type: "SKILL_TARGET_NOT_DIRECTORY", skill: desired.name });
    }
    if (directoryFingerprint(source) !== directoryFingerprint(destination)) {
      throw new ConflictError(destination, { type: "SKILL_CONTENT_MISMATCH", skill: desired.name });
    }
  }
  return operations;
}

/**
 * @param {Pick<Options, "codexHome">} options
 * @param {string} name
 */
function installSkill(options, name) {
  const installer = path.join(repoRoot, "tools/install_skill.py");
  const result = spawnSync(installer, [name, "--codex-home", options.codexHome], {
    cwd: repoRoot,
    encoding: "utf8",
    env: codexEnvironment(options),
  });
  if (result.error) throw new Error(`could not install standalone skill ${name}: ${result.error.message}`);
  if (result.status !== 0) {
    const detail = result.stderr.trim() || result.stdout.trim() || `exit ${result.status}`;
    throw new Error(`standalone skill ${name} installation failed: ${detail}`);
  }
}

/**
 * @param {string} file
 * @returns {Readonly<FileImage>}
 */
function fileImage(file) {
  let stat;
  try {
    stat = fs.lstatSync(file);
  } catch (error) {
    if (isMissingFile(error)) return Object.freeze({ type: "FILE_ABSENT" });
    throw error;
  }
  if (!stat.isFile()) throw new ConflictError(file, { type: "TARGET_NOT_REGULAR_FILE" });
  const content = fs.readFileSync(file);
  return Object.freeze({
    type: "FILE_CONTENT",
    sha256: sha256(content),
    sizeBytes: content.byteLength,
    mode: stat.mode & 0o777,
    content,
  });
}

/**
 * @overload
 * @param {Readonly<FileContent>} image
 * @returns {FileContent}
 */
/**
 * @overload
 * @param {Readonly<FileAbsent | FileContent | StoredFileContent>} image
 * @returns {FileAbsent | FileContent}
 */
/**
 * @param {Readonly<FileAbsent | FileContent | StoredFileContent>} image
 * @returns {FileAbsent | FileContent}
 */
function publicImage(image) {
  if (image.type === "FILE_ABSENT") return image;
  return { type: "FILE_CONTENT", sha256: image.sha256, sizeBytes: image.sizeBytes, mode: image.mode };
}

/**
 * @param {Readonly<FileAbsent | FileContent>} left
 * @param {Readonly<FileAbsent | FileContent>} right
 */
function sameImage(left, right) {
  if (left.type === "FILE_ABSENT" || right.type === "FILE_ABSENT") return left.type === right.type;
  return (left.sha256 === right.sha256 && left.sizeBytes === right.sizeBytes && left.mode === right.mode);
}

/**
 * @param {Readonly<FileImage>} image
 * @param {string} profileName
 * @returns {image is FileContent & { content: Buffer }}
 */
function isManagedProfile(image, profileName) {
  return image.type === "FILE_CONTENT" &&
    image.content.toString("utf8").split("\n", 1)[0] === `${managedMarker} ${profileName}`;
}

/**
 * @param {Buffer} content
 * @param {Readonly<FileImage>} before
 * @param {string} profileName
 */
function preserveCodexHookState(content, before, profileName) {
  if (!isManagedProfile(before, profileName)) return content;
  const current = before.content.toString("utf8");
  const match = /^\[hooks\.state\]\r?$/mu.exec(current);
  if (!match) return content;
  const hookState = Buffer.from(current.slice(match.index));
  return Buffer.concat([content, Buffer.from("\n"), hookState]);
}

function newTransactionId(now = new Date()) {
  const timestamp = now.toISOString().replaceAll(/[-:.]/gu, "");
  return `${timestamp}-${crypto.randomUUID()}`;
}

/**
 * @param {string} file
 * @param {Buffer} content
 */
function atomicWrite(file, content, mode = 0o600) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const temporary = path.join(path.dirname(file), `.${path.basename(file)}.${crypto.randomUUID()}.tmp`);
  try {
    fs.writeFileSync(temporary, content, { mode });
    fs.chmodSync(temporary, mode);
    fs.renameSync(temporary, file);
  } finally {
    if (fs.existsSync(temporary)) fs.rmSync(temporary);
  }
}

/**
 * @param {string} transactionDirectory
 * @param {ProfileTransaction} manifest
 */
function writeManifest(transactionDirectory, manifest) {
  const manifestPath = path.join(transactionDirectory, "manifest.json");
  atomicWrite(manifestPath, Buffer.from(`${JSON.stringify(manifest, null, 2)}\n`));
  return manifestPath;
}

/**
 * @param {string} transactionDirectory
 * @param {Readonly<FileImage>} image
 * @returns {FileAbsent | StoredFileContent}
 */
function storedBefore(transactionDirectory, image) {
  if (image.type === "FILE_ABSENT") return image;
  const backupPath = "files/000-before";
  const absoluteBackup = path.join(transactionDirectory, backupPath);
  fs.mkdirSync(path.dirname(absoluteBackup), { recursive: true });
  fs.writeFileSync(absoluteBackup, image.content, { flag: "wx", mode: 0o600 });
  const copied = fs.readFileSync(absoluteBackup);
  if (sha256(copied) !== image.sha256) throw new Error("backup verification failed");
  return { ...publicImage(image), type: "STORED_FILE_CONTENT", backupPath };
}

/**
 * @param {string} target
 * @param {FileAbsent | StoredFileContent} before
 * @param {Readonly<FileImage>} after
 * @returns {FileChange}
 */
function changeFor(target, before, after) {
  if (before.type === "FILE_ABSENT" && after.type === "FILE_CONTENT") {
    return { type: "FILE_CREATED", target, before, after: publicImage(after) };
  }
  if (before.type === "STORED_FILE_CONTENT" && after.type === "FILE_ABSENT") {
    return { type: "FILE_REMOVED", target, before, after };
  }
  if (before.type === "STORED_FILE_CONTENT" && after.type === "FILE_CONTENT") {
    return { type: "FILE_REPLACED", target, before, after: publicImage(after) };
  }
  throw new Error("unchanged images cannot form a transaction change");
}

/**
 * @param {{ backupRoot: string, operation: ProfileOperation, target: string,
 *   before: Readonly<FileImage>, desired: Readonly<FileImage> }} mutation
 */
function commitMutation({ backupRoot, operation, target, before, desired }) {
  const id = newTransactionId();
  const transactionDirectory = path.join(backupRoot, operation.profileName, id);
  fs.mkdirSync(path.dirname(transactionDirectory), { recursive: true });
  fs.mkdirSync(transactionDirectory);
  const backedUpBefore = storedBefore(transactionDirectory, before);
  const change = changeFor(target, backedUpBefore, desired);
  /** @type {ProfileTransaction} */
  const base = {
    type: "PROFILE_TRANSACTION",
    schemaVersion: 1,
    id,
    createdAt: new Date().toISOString(),
    operation,
    lifecycle: { type: "PREPARED_TRANSACTION" },
    changes: [change],
  };
  validateProfileTransaction(base, "prepared transaction");
  const manifestPath = writeManifest(transactionDirectory, base);

  if (desired.type === "FILE_ABSENT") {
    fs.rmSync(target);
  } else {
    atomicWrite(target, desired.content, desired.mode);
  }

  /** @type {ProfileTransaction} */
  const committed = {
    ...base,
    lifecycle: { type: "COMMITTED_TRANSACTION", committedAt: new Date().toISOString() },
  };
  validateProfileTransaction(committed, "committed transaction");
  writeManifest(transactionDirectory, committed);
  return { type: "COMMITTED_TRANSACTION", id, manifestPath };
}

/**
 * @param {Buffer} content
 * @param {number} mode
 * @returns {Readonly<FileContent & { content: Buffer }>}
 */
function desiredImage(content, mode) {
  return Object.freeze({
    type: "FILE_CONTENT",
    sha256: sha256(content),
    sizeBytes: content.byteLength,
    mode,
    content,
  });
}

/** @typedef {ReturnType<typeof profileContext>} Context */
/** @param {Options} options */
function profileContext(options) {
  const { profile, available, skills, hooks } = loadInputs(requiredOption(options, "profile"));
  const target = path.join(options.codexHome, `${profile.name}.config.toml`);
  const before = fileImage(target);
  const content = preserveCodexHookState(
    renderProfile(profile, available, options.codexHome),
    before,
    profile.name,
  );
  const mode = before.type === "FILE_CONTENT" ? before.mode : 0o600;
  const desired = desiredImage(content, mode);
  if (profile.hookPolicy.mode === "OFF" && hooks.length > 0) {
    throw new UsageError(`profile ${profile.name} selects hook-bearing plugins while hook policy is OFF`);
  }
  const skillOperations = plannedSkillInstalls(profile, skills, options.codexHome);
  return { profile, available, target, before, desired, hooks, skillOperations };
}

/**
 * @param {Context} context
 * @returns {PlannedOperation}
 */
function fileOperation(context) {
  return sameImage(context.before, context.desired)
    ? { type: "FILE_UNCHANGED", target: context.target }
    : context.before.type === "FILE_ABSENT"
      ? { type: "FILE_CREATE_PLANNED", target: context.target }
      : { type: "FILE_REPLACE_PLANNED", target: context.target };
}

/** @param {Context} context */
function hookReview(context) {
  return context.hooks.length === 0
    ? { type: "NO_HOOK_REVIEW_REQUIRED" }
    : { type: "HOOK_REVIEW_REQUIRED", policy: context.profile.hookPolicy.mode, hooks: context.hooks };
}

/**
 * @param {Context} context
 * @param {Observation} observation
 */
function plannedOperations(context, observation) {
  /** @type {PlannedOperation[]} */
  const operations = [];
  const marketplaceName = context.profile.marketplaces[0].name;
  if (!observation.marketplace) {
    operations.push({
      type: "MARKETPLACE_ADD_PLANNED",
      name: marketplaceName,
      repository: observation.source.repository,
      ref: observation.source.ref,
    });
  }
  for (const plugin of ordered(context.profile.plugins)) {
    if (!observation.installed.has(plugin)) {
      operations.push({ type: "PLUGIN_INSTALL_PLANNED", pluginId: `${plugin}@${marketplaceName}` });
    }
  }
  if (context.profile.reconciliation.unselected === "REMOVE_UNSELECTED") {
    const selected = new Set(context.profile.plugins);
    for (const plugin of ordered([...observation.installed].filter((name) => !selected.has(name)))) {
      operations.push({ type: "PLUGIN_REMOVE_PLANNED", pluginId: `${plugin}@${marketplaceName}` });
    }
  }
  operations.push(...context.skillOperations);
  operations.push(fileOperation(context));
  return operations;
}

/** @param {Options} options */
function plan(options) {
  const context = profileContext(options);
  const observation = observeCodex(options, context.profile);
  if (observation.type === "PLUGIN_INVENTORY_FAILED") return observation;
  const mutation = fileOperation(context);
  return {
    type: "PROFILE_PLAN",
    schemaVersion: 1,
    profileName: context.profile.name,
    backupRoot: options.backupRoot,
    mutation,
    operations: plannedOperations(context, observation),
    hookReview: hookReview(context),
    inventoryObservation: observation.inventoryObservation,
  };
}

/** @param {Options} options */
function apply(options) {
  const context = profileContext(options);
  if (context.before.type === "FILE_CONTENT" &&
      !isManagedProfile(context.before, context.profile.name) && !options.replaceExisting) {
    throw new ConflictError(context.target, { type: "UNMANAGED_TARGET" });
  }
  const observation = observeCodex(options, context.profile);
  if (observation.type === "PLUGIN_INVENTORY_FAILED") return observation;
  const operations = plannedOperations(context, observation);
  if (!observation.marketplace) {
    runCodexJson(options, [
      "plugin", "marketplace", "add", observation.source.repository,
      "--ref", observation.source.ref, "--json",
    ]);
  }
  for (const operation of operations.filter((item) => item.type === "PLUGIN_INSTALL_PLANNED")) {
    runCodexJson(options, ["plugin", "add", operation.pluginId, "--json"]);
  }
  for (const operation of operations.filter((item) => item.type === "PLUGIN_REMOVE_PLANNED")) {
    runCodexJson(options, ["plugin", "remove", operation.pluginId, "--json"]);
  }
  for (const operation of operations.filter((item) => item.type === "SKILL_INSTALL_PLANNED")) {
    installSkill(options, operation.name);
  }
  if (sameImage(context.before, context.desired)) {
    if (operations.some(({ type }) => type !== "FILE_UNCHANGED")) {
      return {
        type: "PROFILE_APPLIED",
        schemaVersion: 1,
        profileName: context.profile.name,
        target: context.target,
        operations,
        hookReview: hookReview(context),
        inventoryObservation: observation.inventoryObservation,
      };
    }
    return {
      type: "PROFILE_UP_TO_DATE",
      schemaVersion: 1,
      profileName: context.profile.name,
      target: context.target,
      hookReview: hookReview(context),
      inventoryObservation: observation.inventoryObservation,
    };
  }
  const transaction = commitMutation({
    backupRoot: options.backupRoot,
    operation: { type: "APPLY_PROFILE", profileName: context.profile.name },
    target: context.target,
    before: context.before,
    desired: context.desired,
  });
  return {
    type: "PROFILE_APPLIED",
    schemaVersion: 1,
    profileName: context.profile.name,
    target: context.target,
    operations,
    hookReview: hookReview(context),
    inventoryObservation: observation.inventoryObservation,
    transaction,
  };
}

/**
 * @param {string} transactionDirectory
 * @param {FileAbsent | StoredFileContent} image
 * @returns {FileImage}
 */
function readStoredImage(transactionDirectory, image) {
  if (image.type === "FILE_ABSENT") return image;
  const backup = path.resolve(transactionDirectory, image.backupPath);
  if (!backup.startsWith(`${path.resolve(transactionDirectory)}${path.sep}`)) {
    throw new UsageError("transaction backup path escapes its directory");
  }
  const content = fs.readFileSync(backup);
  if (sha256(content) !== image.sha256 || content.byteLength !== image.sizeBytes) {
    throw new ConflictError(backup, { type: "BACKUP_CONTENT_MISMATCH" });
  }
  return { type: "FILE_CONTENT", sha256: image.sha256, sizeBytes: image.sizeBytes, mode: image.mode, content };
}

/** @param {Options} options */
function rollback(options) {
  const manifestPath = path.resolve(requiredOption(options, "transaction"));
  const resolvedBackupRoot = path.resolve(options.backupRoot);
  if (!manifestPath.startsWith(`${resolvedBackupRoot}${path.sep}`) || path.basename(manifestPath) !== "manifest.json") {
    throw new UsageError("transaction manifest must be inside the configured backup root");
  }
  let transaction = validateProfileTransaction(readJson(manifestPath));
  const expectedManifestPath = path.join(
    resolvedBackupRoot,
    transaction.operation.profileName,
    transaction.id,
    "manifest.json",
  );
  if (manifestPath !== expectedManifestPath) {
    throw new UsageError("transaction manifest path does not match its typed identity");
  }
  const change = transaction.changes[0];
  const current = fileImage(change.target);
  if (transaction.lifecycle.type === "PREPARED_TRANSACTION") {
    if (sameImage(current, publicImage(change.before))) {
      return {
        type: "PROFILE_ALREADY_RESTORED",
        schemaVersion: 1,
        profileName: transaction.operation.profileName,
        target: change.target,
      };
    }
    if (sameImage(current, change.after)) {
      transaction = {
        ...transaction,
        lifecycle: { type: "COMMITTED_TRANSACTION", committedAt: new Date().toISOString() },
      };
      validateProfileTransaction(transaction, manifestPath);
      writeManifest(path.dirname(manifestPath), transaction);
    }
  }
  if (!sameImage(current, change.after)) {
    throw new ConflictError(change.target, {
      type: "CURRENT_CONTENT_MISMATCH",
      expected: publicImage(change.after),
      actual: publicImage(current),
    });
  }
  const desired = readStoredImage(path.dirname(manifestPath), change.before);
  const profileName = transaction.operation.profileName;
  const rollbackTransaction = commitMutation({
    backupRoot: options.backupRoot,
    operation: { type: "ROLLBACK_PROFILE", profileName, reversesTransactionId: transaction.id },
    target: change.target,
    before: current,
    desired,
  });
  return {
    type: "PROFILE_ROLLED_BACK",
    schemaVersion: 1,
    profileName,
    target: change.target,
    transaction: rollbackTransaction,
  };
}

/** @param {Options} options */
function status(options) {
  const context = profileContext(options);
  const observation = observeCodex(options, context.profile);
  if (observation.type === "PLUGIN_INVENTORY_FAILED") return observation;
  const operations = plannedOperations(context, observation);
  const changesRequired = operations.some(({ type }) => type !== "FILE_UNCHANGED");
  return !changesRequired
    ? {
        type: "PROFILE_UP_TO_DATE",
        schemaVersion: 1,
        profileName: context.profile.name,
        target: context.target,
        hookReview: hookReview(context),
        inventoryObservation: observation.inventoryObservation,
      }
    : {
        type: "PROFILE_CHANGES_REQUIRED",
        schemaVersion: 1,
        profileName: context.profile.name,
        target: context.target,
        current: publicImage(context.before),
        desired: publicImage(context.desired),
        operations,
        hookReview: hookReview(context),
        inventoryObservation: observation.inventoryObservation,
      };
}

class UsageError extends Error {}
class UnsupportedCodexError extends Error {
  /**
   * @param {string} actual
   * @param {string} required
   */
  constructor(actual, required) {
    super(`unsupported Codex CLI version ${actual}; requires ${required}`);
    this.actual = actual;
    this.required = required;
  }
}
class ConflictError extends Error {
  /**
   * @param {string} target
   * @param {{ type: string } & Record<string, unknown>} reason
   */
  constructor(target, reason) {
    super(`conflict at ${target}`);
    this.target = target;
    this.reason = reason;
  }
}

/**
 * @param {Options} options
 * @param {"profile" | "transaction"} name
 */
function requiredOption(options, name) {
  const value = options[name];
  if (!value) throw new UsageError(`missing --${name}`);
  return value;
}

/**
 * @param {string | undefined} value
 * @returns {value is Command}
 */
function isCommand(value) {
  return value === "plan" || value === "apply" || value === "status" || value === "rollback";
}

/**
 * @param {string[]} argv
 * @returns {Options & { command: Command, replaceExisting: boolean }}
 */
function parseArgs(argv) {
  const [command, ...rest] = argv;
  if (!isCommand(command)) {
    throw new UsageError("usage: profile-lifecycle.mjs <plan|apply|status|rollback> [options]");
  }
  /** @type {{ command: Command, replaceExisting: boolean } & Partial<Record<OptionField, string>>} */
  const options = { command, replaceExisting: false };
  for (let index = 0; index < rest.length; index += 1) {
    const argument = rest[index] ?? "";
    if (argument === "--replace-existing") {
      if (options.replaceExisting) throw new UsageError("duplicate option: --replace-existing");
      options.replaceExisting = true;
      continue;
    }
    /** @type {Map<string, OptionField>} */
    const fields = new Map([
      ["--profile", "profile"],
      ["--transaction", "transaction"],
      ["--codex-home", "codexHome"],
      ["--backup-root", "backupRoot"],
    ]);
    const field = fields.get(argument);
    if (!field) throw new UsageError(`unknown option: ${argument}`);
    if (options[field]) throw new UsageError(`duplicate option: ${argument}`);
    const value = rest[index + 1];
    if (!value || value.startsWith("--")) throw new UsageError(`missing value for ${argument}`);
    options[field] = path.resolve(value);
    if (field === "profile") options[field] = value;
    index += 1;
  }
  const codexHome = options.codexHome ?? defaultCodexHome();
  const backupRoot = options.backupRoot ?? (process.env.SLOPSENTRAL_BACKUP_ROOT
    ? path.resolve(process.env.SLOPSENTRAL_BACKUP_ROOT)
    : path.join(codexHome, "backups/slopsentral"));
  if (command === "rollback" && options.profile) {
    throw new UsageError("--profile is not valid for rollback; the transaction owns its profile identity");
  }
  if (command !== "rollback" && options.transaction) {
    throw new UsageError(`--transaction is not valid for ${command}`);
  }
  if (command !== "apply" && options.replaceExisting) {
    throw new UsageError(`--replace-existing is not valid for ${command}`);
  }
  return { ...options, codexHome, backupRoot };
}

/** @typedef {"profile" | "transaction" | "codexHome" | "backupRoot"} OptionField */

function defaultCodexHome() {
  if (process.env.CODEX_HOME) return path.resolve(process.env.CODEX_HOME);
  if (!process.env.HOME) throw new UsageError("--codex-home is required when CODEX_HOME and HOME are unavailable");
  return path.join(process.env.HOME, ".codex");
}

/** @param {unknown} value */
function emit(value) {
  process.stdout.write(`${JSON.stringify(value, null, 2)}\n`);
}

function main() {
  try {
    const options = parseArgs(process.argv.slice(2));
    const result = options.command === "plan" ? plan(options)
      : options.command === "apply" ? apply(options)
      : options.command === "status" ? status(options)
      : rollback(options);
    emit(result);
    if (result.type === "PLUGIN_INVENTORY_FAILED") process.exitCode = 1;
  } catch (error) {
    if (error instanceof UnsupportedCodexError) {
      emit({
        type: "UNSUPPORTED_CODEX_VERSION",
        schemaVersion: 1,
        actual: error.actual,
        required: error.required,
      });
      process.exitCode = 2;
      return;
    }
    if (error instanceof UsageError || error instanceof ProfileContractError) {
      emit({ type: "PROFILE_INVALID_REQUEST", schemaVersion: 1, message: error.message });
      process.exitCode = 2;
      return;
    }
    if (error instanceof ConflictError) {
      emit({ type: "PROFILE_CONFLICT", schemaVersion: 1, target: error.target, reason: error.reason });
      process.exitCode = 3;
      return;
    }
    emit({ type: "PROFILE_IO_FAILURE", schemaVersion: 1, message: messageOf(error) });
    process.exitCode = 1;
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main();

export { apply, installSkill, parseArgs, plan, plannedSkillInstalls, renderProfile, rollback, status,
  commitMutation, fileImage, desiredImage, sameImage };
