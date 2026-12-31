#!/usr/bin/env node

import fs from "node:fs";
import { validateResourceReference } from "./resource-contract.mjs";
import { auditCatalog, loadCatalog } from "./catalog.mjs";
import path from "node:path";
import process from "node:process";
import { validateFieldObservations, fieldObservationFindings } from "./routing-field-observations.mjs";
import { validateWorkflowProfile } from "./validate-profile-contracts.mjs";
import { currentSourceEvidenceFindings } from "./routing-source-evidence.mjs";
import { delimitFrontmatter, descriptionIssues, hostInvocationIssues, loadSkillFacts } from "./skill-facts.mjs";

/** @import { PluginManifest, Reference, RoutingCase } from "./source-types.mts" */
/** @typedef {Record<"AGENT" | "HOOK" | "PLUGIN" | "PROFILE" | "SKILL", Set<string>>} PrimitiveIndex */
// This script tests raw JSON, field by field. A parameter that is not tested yet has the type
// `any`, because a named shape would claim the result of the test.

const args = process.argv.slice(2);
const repoArgument = args.includes("--repo") ? args[args.indexOf("--repo") + 1] : undefined;
const repoRoot = repoArgument ? path.resolve(repoArgument) : process.cwd();
const sourceRoot = path.join(repoRoot, "source");

const routingCaseTypes = new Set([
  "COVERAGE_GAP",
  "TRIGGER_MISS",
  "WRONG_PRIMITIVE",
  "LOADED_BYPASSED",
  "ADAPTER_DRIFT",
  "SCHEMA_FRICTION",
  "SETUP_FRICTION",
]);

const codexHookEvents = new Set([
  "SessionStart",
  "PreToolUse",
  "PermissionRequest",
  "PostToolUse",
  "PreCompact",
  "PostCompact",
  "UserPromptSubmit",
  "SubagentStart",
  "SubagentStop",
  "Stop",
]);

const codexHooksConfigKeys = new Set(["hooks"]);
const codexHookGroupKeys = new Set(["matcher", "hooks"]);
const codexCommandHookKeys = new Set([
  "type",
  "command",
  "commandWindows",
  "timeout",
  "statusMessage",
  "additionalContextLimit",
]);
const pluginEvalBenchmarkKeys = new Set([
  "$schema",
  "type",
  "kind",
  "schemaVersion",
  "version",
  "targetKind",
  "targetName",
  "runner",
  "workspace",
  "targetProvisioning",
  "verifiers",
  "notes",
  "setupQuestions",
  "scenarios",
]);
const pluginEvalRunnerKeys = new Set(["type", "model", "sandbox", "approvalPolicy", "extraArgs"]);
const pluginEvalWorkspaceKeys = new Set(["type", "sourcePath", "setupMode", "preserve"]);
const pluginEvalTargetProvisioningKeys = new Set(["type", "mode"]);
const pluginEvalVerifierKeys = new Set(["type", "commands", "timeoutSeconds"]);
const pluginEvalReadOnlyVerifier = "git diff --check";
// Matches the execution runtime's per-process ceiling.
const pluginEvalVerifierMaxSeconds = 600;
const pluginEvalLocalVerifierPrefixes = [
  "./gradlew ",
  "git diff --check",
  "node source/",
  "node tools/",
  "uv run --locked python -m unittest source/",
  "uv run --locked --script source/",
];
const pluginEvalScenarioKeys = new Set([
  "type",
  "id",
  "title",
  "purpose",
  "routingCaseIds",
  "expectedPrimitive",
  "userInput",
  "successChecklist",
  "verifierCommands",
  "requires",
  "absent",
]);
const pluginEvalPrimitiveKeys = new Set(["type", "name"]);

/** @type {string[]} */
const findings = [];

/** @param {string} message */
function fail(message) {
  findings.push(message);
}

/** @param {string} relativePath */
function readJson(relativePath) {
  const absolutePath = path.join(repoRoot, relativePath);
  try {
    return JSON.parse(fs.readFileSync(absolutePath, "utf8"));
  } catch (error) {
    fail(`${relativePath}: invalid JSON (${error instanceof Error ? error.message : error})`);
    return null;
  }
}

/** @param {string} relativePath */
function readDirNames(relativePath) {
  const absolutePath = path.join(repoRoot, relativePath);
  if (!fs.existsSync(absolutePath)) return [];
  return fs
    .readdirSync(absolutePath, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => entry.name)
    .sort();
}

/**
 * @param {string} relativePath
 * @param {(file: string) => boolean} [predicate]
 */
function listFiles(relativePath, predicate = () => true) {
  const root = path.join(repoRoot, relativePath);
  if (!fs.existsSync(root)) return [];
  /** @type {string[]} */
  const output = [];
  /** @param {string} directory */
  const visit = (directory) => {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const absolutePath = path.join(directory, entry.name);
      if (entry.isDirectory()) {
        visit(absolutePath);
      } else if (predicate(absolutePath)) {
        output.push(absolutePath);
      }
    }
  };
  visit(root);
  return output.sort();
}

/** @param {string} absolutePath */
function relativeToRepo(absolutePath) {
  return path.relative(repoRoot, absolutePath).split(path.sep).join("/");
}

// Native bootstraps and launchers can delegate to an explicit Python entry point.
const shellInterfaces = new Set([
  "bin/slopsentral",
  "source/skills/cli-creator/assets/personal-size.zsh",
  "source/skills/python-tooling/scripts/python-scaffold",
  "tools/install-pi.sh",
]);

// Portable consumers carry the existing project minimum without an ambient project.
for (const root of ["bin", "source", "tools"]) {
  for (const file of listFiles(root, file => !file.split(path.sep).includes("__pycache__"))) {
    const script = fs.readFileSync(file, "utf8");
    const relative = relativeToRepo(file);
    const launcher = script.replace(/\n.*$/s, "");
    const executable = (fs.statSync(file).mode & 0o111) !== 0;
    if (executable && path.basename(path.dirname(file)) === "bin" && path.extname(file)) {
      fail(`${relative}: public commands in bin must have extensionless names`);
    }
    if (!shellInterfaces.has(relative) && (/\.(?:sh|bash|zsh|ksh|fish)$/.test(file)
        || /^#![^\n]*(?:\/|\s)(?:sh|bash|dash|zsh|ksh|fish)(?:\s|$)/.test(launcher))) {
      fail(`${relative}: use a Python script with uv for automation`);
    }
    if (/^#![^\n]*(?:\/|\s)python(?:[23](?:\.\d+)?)?(?:\s|$)/.test(launcher)) {
      fail(`${relative}: use a uv launcher for portable Python scripts`);
    }
    if (!launcher.startsWith("#!") || !(script.includes("# /// script\n") || /\buv\s+run\b/.test(launcher))) continue;
    const metadata = script.match(/^# \/\/\/ script\n([\s\S]*?)^# \/\/\/$/m)?.[1];
    if (!/^# dependencies\s*=\s*\[/m.test(metadata ?? "")) {
      fail(`${relative}: declare dependencies in the PEP 723 header, including an empty list for standard-library scripts`);
    }
    if (!metadata || !/^# required-version = ">=0\.12\.9"$/m.test(metadata)) {
      fail(`${relativeToRepo(file)}: portable uv script must declare the existing uv >=0.12.9 minimum`);
    }
    if (launcher !== "#!/usr/bin/env -S uv run --locked --script") {
      fail(`${relative}: direct portable uv script must use uv run --locked --script`);
    }
    const lock = file.endsWith(".tmpl") ? file.slice(0, -5) + ".lock.tmpl" : file + ".lock";
    if (!fs.statSync(lock, { throwIfNoEntry: false })?.isFile()) {
      fail(`${relative}: portable uv script needs its adjacent lockfile`);
    }
  }
}

const agentFields = new Set(["name", "description", "model", "delegation"]);

/**
 * @param {string} relativePath
 * @param {{ agent?: boolean }} [options]
 * @returns {Record<string, string>}
 */
function parseFrontmatter(relativePath, { agent = false } = {}) {
  const absolutePath = path.join(repoRoot, relativePath);
  if (!fs.existsSync(absolutePath)) {
    fail(`${relativePath}: missing frontmatter file`);
    return {};
  }
  const frontmatter = delimitFrontmatter(fs.readFileSync(absolutePath, "utf8"));
  if (frontmatter.type === "FRONTMATTER_UNREADABLE") {
    fail(`${relativePath}: frontmatter: UNREADABLE: ${frontmatter.reason}`);
    return {};
  }
  /** @type {Record<string, string>} */
  const fields = {};
  for (const line of frontmatter.text.split("\n")) {
    if (!line.trim() || line.trimStart().startsWith("#")) continue;
    const [, name, value] = line.match(/^([A-Za-z0-9_-]+):\s*(.*)$/) ?? [];
    if (agent && (name === undefined || !agentFields.has(name) || Object.hasOwn(fields, name))) {
      fail(`${relativePath}: invalid agent frontmatter, use unique plain keys`);
      continue;
    }
    if (name === undefined || value === undefined) continue;
    fields[name] = value.trim().replace(/^["']|["']$/g, "");
  }
  return fields;
}

/** @param {Iterable<string>} values */
function sorted(values) {
  return [...values].sort();
}

/**
 * @param {Map<string, string[]>} index
 * @param {string} name
 * @param {string} owner
 */
function addOwner(index, name, owner) {
  const owners = index.get(name) ?? [];
  owners.push(owner);
  index.set(name, owners);
}

/**
 * @param {string} owner
 * @param {string} kind
 * @param {Reference[] | undefined} refs
 */
function assertUniqueRefs(owner, kind, refs) {
  const counts = new Map();
  for (const ref of refs ?? []) {
    counts.set(ref.name, (counts.get(ref.name) ?? 0) + 1);
  }
  for (const [name, count] of counts) {
    if (count > 1) {
      fail(`${owner}: ${kind} reference ${name} appears ${count} times`);
    }
  }
}

/**
 * @param {any} ref
 * @param {string} owner
 */
function validatePrimitiveRef(ref, owner) {
  if (!ref || typeof ref !== "object") {
    fail(`${owner}: invalid primitive reference`);
    return;
  }
  if (ref.source?.type !== "LOCAL_SOURCE" || ref.source?.path !== "./") {
    fail(`${owner}: ${ref.name ?? "<unnamed>"} must use LOCAL_SOURCE ./`);
  }
  if (!ref.path || !ref.name || !ref.type) {
    fail(`${owner}: primitive reference is missing type, name, or path`);
    return;
  }

  if (ref.type === "RESOURCE") {
    const refined = validateResourceReference(ref);
    if (refined.type !== 'RESOURCE_REFERENCE_VALID') {
      fail(`${owner}: RESOURCE reference violates its schema`);
      return;
    }
    ref = refined.reference;
  }
  const relativePath = `source/${ref.path}`;
  const absolutePath = path.join(repoRoot, relativePath);
  if (!fs.existsSync(absolutePath)) {
    fail(`${owner}: ${ref.type} ${ref.name} points at missing ${relativePath}`);
    return;
  }

  if (ref.type === "SKILL") {
    const skillFile = path.join(relativePath, "SKILL.md");
    const fields = parseFrontmatter(skillFile);
    if (fields.name !== ref.name) {
      fail(`${owner}: skill ${ref.name} path ${ref.path} has frontmatter name ${fields.name ?? "<missing>"}`);
    }
    validateSkillDescription(skillFile, fields, owner);
  } else if (ref.type === "AGENT") {
    const fields = parseFrontmatter(relativePath, { agent: true });
    if (fields.delegation !== undefined && !["read-only", "writer"].includes(fields.delegation)) {
      fail(`${owner}: agent ${ref.name} has invalid delegation role`);
    }
    if (fields.name !== ref.name) {
      fail(`${owner}: agent ${ref.name} path ${ref.path} has frontmatter name ${fields.name ?? "<missing>"}`);
    }
  } else if (ref.type === "HOOK") {
    const hook = readJson(relativePath);
    if (hook?.name !== ref.name) {
      fail(`${owner}: hook ${ref.name} path ${ref.path} has manifest name ${hook?.name ?? "<missing>"}`);
    }
    if (hook?.path && !fs.existsSync(path.join(sourceRoot, hook.path))) {
      fail(`${owner}: hook ${ref.name} adapter path source/${hook.path} is missing`);
    }
    if (hook?.path) {
      validateHookAdapter(ref.name, hook.path);
      validateInstructionContext(hook);
    }
  } else if (ref.type === "RESOURCE") {
    let candidate = absolutePath;
    while (candidate !== sourceRoot) {
      if (fs.lstatSync(candidate).isSymbolicLink()) { fail(`${owner}: resource path must not follow symbolic links`); break; }
      candidate = path.dirname(candidate);
    }
    if (!fs.lstatSync(absolutePath).isFile()) fail(`${owner}: resource must name one regular file`);
  } else if (ref.type === "INSTRUCTION") {
    if (!fs.statSync(absolutePath).isFile()) {
      fail(`${owner}: instruction ${ref.name} must point at a file`);
    }
  } else {
    fail(`${owner}: unsupported primitive type ${ref.type}`);
  }

  for (const dependency of ref.dependsOn ?? []) {
    validatePrimitiveRef(dependency, `${owner} dependency of ${ref.name}`);
  }
}

/** @param {{ name: string, path: string, dependsOn?: Reference[] }} metadata */
function validateInstructionContext(metadata) {
  const adapter = readJson(`source/${metadata.path}`);
  if (!adapter?.hooks) return;
  for (const [event, groups] of Object.entries(adapter.hooks)) {
    if (!Array.isArray(groups)) continue;
    for (const group of groups) {
      if (!Array.isArray(group?.hooks)) continue;
      for (const handler of group.hooks) {
        const command = typeof handler?.command === 'string' ? String(handler.command) : '';
        const match = command.match(/^uv run (?:--locked )?--script hooks\/inject-instruction-context\.py(?:\s+(.*))?$/u);
        if (!match) continue;
        const words = match[1]?.split(/\s+/u) ?? [];
        // One optional flag appends the user's private instruction file; the rest name policies.
        const userFlags = words.filter(word => word === '--user-instructions').length;
        if (userFlags > 1) fail(`${metadata.name}: --user-instructions may appear once`);
        const args = words.filter(word => word !== '--user-instructions');
        const selected = args.filter((_, index) => index % 2 === 1);
        const declarations = (metadata.dependsOn ?? []).filter(ref => ref.type === 'INSTRUCTION');
        const names = declarations.map(ref => ref.name);
        if (args.length === 0 || args.length % 2 ||
            args.some((arg, index) => index % 2 === 0 && arg !== '--instruction') ||
            new Set(selected).size !== selected.length ||
            JSON.stringify(sorted(selected)) !== JSON.stringify(sorted(names))) {
          fail(`${metadata.name}: instruction arguments must exactly match canonical instruction dependencies`);
        }
        if (declarations.some(ref => ref.path !== `instructions/${ref.name}.md`)) {
          fail(`${metadata.name}: context policies must use canonical instructions/<name>.md paths`);
        }
        if (event !== 'SessionStart' || group.matcher !== '^(startup|resume|clear|compact)$') {
          fail(`${metadata.name}: instruction context must cover the complete SessionStart lifecycle`);
        }
        if (handler.additionalContextLimit !== 8192) {
          fail(`${metadata.name}: instruction context requires the bounded 8192 token host budget`);
        }
      }
    }
  }
}

/**
 * @param {string} hookName
 * @param {string} adapterPath
 */
function validateHookAdapter(hookName, adapterPath) {
  const relativePath = `source/${adapterPath}`;
  const adapter = readJson(relativePath);
  if (!adapter) return;
  validateCodexHookAdapterShape(hookName, relativePath, adapter);
  /** @type {string[]} */
  const commands = [];
  collectHookCommands(adapter, commands);
  if (commands.length === 0) {
    fail(`${relativePath}: hook adapter ${hookName} does not define any command hooks`);
  }
  for (const command of commands) {
    const hookLaunch = /uv run (--locked )?--script (hooks\/[A-Za-z0-9_.-]+)(?=\s|$)/g;
    const launches = [...command.matchAll(hookLaunch)];
    if (launches[0]?.index !== 0) {
      fail(`${relativePath}: hook command must call uv run --locked --script hooks/<script>: ${command}`);
      continue;
    }
    for (const [, locked, hookScript = ""] of launches) {
      const scriptPath = path.join(sourceRoot, hookScript);
      if (!locked) {
        fail(`${relativePath}: uv hook command must use --locked: ${hookScript}`);
      }
      if (!fs.existsSync(scriptPath) || !fs.statSync(scriptPath + '.lock', { throwIfNoEntry: false })?.isFile()) {
        fail(`${relativePath}: missing uv hook script or adjacent lockfile: ${hookScript}`);
        continue;
      }
      const script = fs.readFileSync(scriptPath, 'utf8');
      if (!script.includes('# /// script\n') || !script.includes('# no-build = true'))
        fail(`${relativePath}: uv hook must declare PEP 723 metadata and no-build: ${hookScript}`);
    }
  }
}

/**
 * @param {string} owner
 * @param {object} value
 * @param {ReadonlySet<string>} allowedKeys
 */
function validateAllowedKeys(owner, value, allowedKeys) {
  for (const key of Object.keys(value)) {
    if (!allowedKeys.has(key)) {
      fail(`${owner}: unsupported key ${key}`);
    }
  }
}

/**
 * @param {string} hookName
 * @param {string} relativePath
 * @param {any} adapter
 */
function validateCodexHookAdapterShape(hookName, relativePath, adapter) {
  if (!adapter || typeof adapter !== "object" || Array.isArray(adapter)) {
    fail(`${relativePath}: Codex hook config ${hookName} must be an object`);
    return;
  }
  validateAllowedKeys(relativePath, adapter, codexHooksConfigKeys);
  if (!adapter.hooks || typeof adapter.hooks !== "object" || Array.isArray(adapter.hooks)) {
    fail(`${relativePath}: hooks must be an object`);
    return;
  }

  for (const [eventName, matcherGroups] of Object.entries(adapter.hooks)) {
    const eventOwner = `${relativePath}: hooks.${eventName}`;
    if (!codexHookEvents.has(eventName)) {
      fail(`${eventOwner}: unsupported Codex hook event`);
    }
    if (!Array.isArray(matcherGroups)) {
      fail(`${eventOwner}: event value must be an array`);
      continue;
    }
    for (const [groupIndex, matcherGroup] of matcherGroups.entries()) {
      const groupOwner = `${eventOwner}[${groupIndex}]`;
      if (!matcherGroup || typeof matcherGroup !== "object" || Array.isArray(matcherGroup)) {
        fail(`${groupOwner}: matcher group must be an object`);
        continue;
      }
      validateAllowedKeys(groupOwner, matcherGroup, codexHookGroupKeys);
      if (matcherGroup.matcher !== undefined && typeof matcherGroup.matcher !== "string") {
        fail(`${groupOwner}: matcher must be a string when present`);
      }
      if (!Array.isArray(matcherGroup.hooks) || matcherGroup.hooks.length === 0) {
        fail(`${groupOwner}: hooks must be a non-empty array`);
        continue;
      }
      for (const [handlerIndex, handler] of matcherGroup.hooks.entries()) {
        const handlerOwner = `${groupOwner}.hooks[${handlerIndex}]`;
        if (!handler || typeof handler !== "object" || Array.isArray(handler)) {
          fail(`${handlerOwner}: hook handler must be an object`);
          continue;
        }
        validateAllowedKeys(handlerOwner, handler, codexCommandHookKeys);
        if (handler.type !== "command") {
          fail(`${handlerOwner}: type must be command`);
        }
        if (typeof handler.command !== "string" || !handler.command.trim()) {
          fail(`${handlerOwner}: command must be a non-empty string`);
        }
        if (handler.commandWindows !== undefined && typeof handler.commandWindows !== "string") {
          fail(`${handlerOwner}: commandWindows must be a string when present`);
        }
        if (
          handler.timeout !== undefined &&
          (!Number.isInteger(handler.timeout) || handler.timeout <= 0)
        ) {
          fail(`${handlerOwner}: timeout must be a positive integer when present`);
        }
        if (handler.statusMessage !== undefined && typeof handler.statusMessage !== "string") {
          fail(`${handlerOwner}: statusMessage must be a string when present`);
        }
        if (
          handler.additionalContextLimit !== undefined &&
          (!Number.isInteger(handler.additionalContextLimit) || handler.additionalContextLimit < 0)
        ) {
          fail(`${handlerOwner}: additionalContextLimit must be a non-negative integer when present`);
        }
      }
    }
  }
}

/**
 * @param {unknown} value
 * @param {string[]} commands
 */
function collectHookCommands(value, commands) {
  if (Array.isArray(value)) {
    for (const item of value) collectHookCommands(item, commands);
    return;
  }
  if (!value || typeof value !== "object") return;
  if ("command" in value && typeof value.command === "string") commands.push(value.command);
  for (const child of Object.values(value)) collectHookCommands(child, commands);
}

/**
 * @param {string} relativePath
 * @param {Record<string, string>} fields
 * @param {string} owner
 */
function validateSkillDescription(relativePath, fields, owner) {
  const description = fields.description ?? "";
  const wordCount = description.split(/\s+/).filter(Boolean).length;
  if (!description) {
    fail(`${owner}: ${relativePath} is missing a description`);
  }
  if (description === "Internal consolidated skill from a prior migration source.") {
    fail(`${owner}: ${relativePath} exposes placeholder migration text`);
  }
  if (wordCount > 0 && wordCount < 8) {
    fail(`${owner}: ${relativePath} description is too short to route reliably`);
  }
}

/** @param {string} pluginName */
function pluginManifestPath(pluginName) {
  return `source/plugins/${pluginName}/plugin.json`;
}

const marketplace = readJson("source/adaptable.marketplace.json");
if (!marketplace) process.exit(1);

const pluginDirs = readDirNames("source/plugins");
/** @type {Map<string, PluginManifest>} */
const pluginManifests = new Map();
for (const pluginName of pluginDirs) {
  const manifest = readJson(pluginManifestPath(pluginName));
  if (manifest) pluginManifests.set(pluginName, manifest);
}

const catalogPlugins = new Map();
for (const entry of marketplace.plugins ?? []) {
  catalogPlugins.set(entry.name, entry);
  const pluginName = entry.plugin?.name;
  const pluginPath = entry.plugin?.source?.path?.replace(/^\.\//, "");
  if (!pluginName || !pluginPath) {
    fail(`source/adaptable.marketplace.json: plugin entry ${entry.name ?? "<unnamed>"} is missing plugin reference data`);
    continue;
  }
  const manifest = pluginManifests.get(pluginName);
  if (!manifest) {
    fail(`source/adaptable.marketplace.json: plugin entry ${entry.name} points at missing ${pluginName}`);
    continue;
  }
  if (pluginPath !== `plugins/${pluginName}`) {
    fail(`source/adaptable.marketplace.json: plugin ${pluginName} must reference ./plugins/${pluginName}`);
  }
  if (manifest.name !== entry.name || manifest.name !== pluginName) {
    fail(`source/adaptable.marketplace.json: plugin entry ${entry.name} does not match manifest name ${manifest.name}`);
  }
  if (manifest.version !== entry.plugin.version) {
    fail(`source/adaptable.marketplace.json: plugin ${pluginName} version ${entry.plugin.version} does not match manifest ${manifest.version}`);
  }
}

for (const pluginName of pluginDirs) {
  if (!catalogPlugins.has(pluginName)) {
    fail(`${pluginManifestPath(pluginName)}: plugin is missing from source/adaptable.marketplace.json`);
  }
}

const catalogSkillNames = new Set();
for (const ref of marketplace.skills ?? []) {
  catalogSkillNames.add(ref.name);
  validatePrimitiveRef(ref, "source/adaptable.marketplace.json");
}
for (const ref of marketplace.agents ?? []) validatePrimitiveRef(ref, "source/adaptable.marketplace.json");
for (const ref of marketplace.hooks ?? []) validatePrimitiveRef(ref, "source/adaptable.marketplace.json");
for (const ref of marketplace.instructions ?? []) validatePrimitiveRef(ref, "source/adaptable.marketplace.json");
for (const ref of marketplace.resources ?? []) {
  if (ref.type !== 'RESOURCE') fail('source/adaptable.marketplace.json: resources must contain RESOURCE references');
  validatePrimitiveRef(ref, "source/adaptable.marketplace.json");
}

/**
 * Every skill that a manifest names, in any field and in any inline `dependsOn`. The closure ships each of them.
 * @param {PluginManifest} manifest
 * @returns {Set<string>}
 */
function referencedSkills(manifest) {
  const { skills = [], agents = [], hooks = [], instructions = [], resources = [] } = manifest;
  const names = new Set();
  /** @param {Reference} ref */
  const visit = (ref) => {
    if (ref?.type === "SKILL") names.add(ref.name);
    for (const dependency of ref?.dependsOn ?? []) visit(dependency);
  };
  for (const ref of [...skills, ...agents, ...hooks, ...instructions, ...resources]) visit(ref);
  return names;
}

/** @type {Map<string, string[]>} */
const skillOwners = new Map();
/** @type {Map<string, string[]>} */
const agentOwners = new Map();
/** @type {Map<string, string[]>} */
const hookOwners = new Map();

for (const [pluginName, manifest] of pluginManifests) {
  const owner = pluginManifestPath(pluginName);
  for (const field of /** @type {const} */ (["role", "scope", "dailyDriver", "notFor"])) {
    if (!manifest.metadata?.[field]) {
      fail(`${owner}: metadata.${field} is required for routing and disambiguation`);
    }
  }
  assertUniqueRefs(owner, "skill", manifest.skills);
  assertUniqueRefs(owner, "agent", manifest.agents);
  assertUniqueRefs(owner, "hook", manifest.hooks);
  assertUniqueRefs(owner, "instruction", manifest.instructions);
  assertUniqueRefs(owner, "resource", manifest.resources);
  for (const name of referencedSkills(manifest)) addOwner(skillOwners, name, pluginName);
  for (const ref of manifest.skills ?? []) {
    validatePrimitiveRef(ref, owner);
    if (!catalogSkillNames.has(ref.name)) {
      fail(`${owner}: skill ${ref.name} is composed but not listed as a standalone marketplace primitive`);
    }
  }
  for (const ref of manifest.agents ?? []) {
    validatePrimitiveRef(ref, owner);
    addOwner(agentOwners, ref.name, pluginName);
  }
  for (const ref of manifest.hooks ?? []) {
    validatePrimitiveRef(ref, owner);
    addOwner(hookOwners, ref.name, pluginName);
  }
  for (const ref of manifest.instructions ?? []) validatePrimitiveRef(ref, owner);
  for (const ref of manifest.resources ?? []) {
    if (ref.type !== 'RESOURCE') fail(`${owner}: resources must contain RESOURCE references`);
    validatePrimitiveRef(ref, owner);
  }
}

// A hook's own `dependsOn` may still carry a skill into another plugin; only manifest references are exclusive.
for (const [skill, plugins] of skillOwners) {
  if (plugins.length > 1) {
    fail(`${plugins.map(pluginManifestPath).join(", ")}: ${skill} is referenced by ${plugins.length} plugins; reference each skill from one plugin`);
  }
}

// Canonical closure permits reuse; profile selection checks hook activation.
try {
  for (const finding of auditCatalog(loadCatalog(repoRoot))) fail(finding);
} catch (error) {
  fail(`catalog: ${error instanceof Error ? error.message : error}`);
}

for (const hookPath of listFiles("source/hooks", (file) => file.endsWith(".hook.json"))) {
  const relativePath = relativeToRepo(hookPath);
  const hook = readJson(relativePath);
  if (!hook?.name) continue;
  if (Object.hasOwn(hook, "codexActivation") && !["automatic", "opt-in"].includes(hook.codexActivation)) {
    fail(`${relativePath}: codexActivation must be automatic or opt-in`);
  }
  if (Object.hasOwn(hook, "claudeActivation") && !["automatic", "opt-in"].includes(hook.claudeActivation)) {
    fail(`${relativePath}: claudeActivation must be automatic or opt-in`);
  }
  /** @type {Reference[]} */
  const references = marketplace.hooks ?? [];
  if (!references.some(ref => ref.name === hook.name && ref.path === path.relative(sourceRoot, hookPath))) {
    fail(`${relativePath}: hook ${hook.name} must have a canonical marketplace reference`);
  }
}

for (const profilePath of listFiles("source/profiles", (file) => file.endsWith(".json"))) {
  const relativePath = relativeToRepo(profilePath);
  const profile = readJson(relativePath);
  if (!profile) continue;
  try {
    validateWorkflowProfile(profile, relativePath);
  } catch (error) {
    fail(error instanceof Error ? error.message : String(error));
    continue;
  }
  if (profile.name !== path.basename(profilePath, ".json")) {
    fail(`${relativePath}: profile name must match its filename`);
  }
  const selectedPlugins = profile.plugins ?? [];
  for (const pluginName of selectedPlugins) {
    if (!pluginManifests.has(pluginName)) {
      fail(`${relativePath}: profile references missing plugin ${pluginName}`);
    }
  }
  if (!(profile.validation?.commands ?? []).includes("node tools/validate-source-graph.mjs")) {
    fail(`${relativePath}: validation.commands must include node tools/validate-source-graph.mjs`);
  }
}

if (fs.existsSync(path.join(repoRoot, ".codex/hooks.json"))) {
  const codexHooks = readJson(".codex/hooks.json");
  if (codexHooks) validateCodexHookAdapterShape("repo-local", ".codex/hooks.json", codexHooks);
}

const primitiveIndex = buildPrimitiveIndex();
for (const casesPath of listFiles("source/evals", (file) => file.endsWith(".json"))) {
  validateRoutingCaseSet(relativeToRepo(casesPath), primitiveIndex);
}
const routingCases = buildRoutingCaseIndex();
validatePluginRoutingCoverage(routingCases);
for (const observationsPath of listFiles("source/evals", (file) => file.endsWith(".json"))) {
  validateRoutingFieldObservationSet(relativeToRepo(observationsPath), routingCases);
}
/** @type {Map<string, string[]>} */
const pluginBenchmarkPaths = new Map();
for (const benchmarkPath of listFiles("source/evals", (file) => file.endsWith(".json"))) {
  const relativePath = relativeToRepo(benchmarkPath);
  const targetName = validatePluginEvalBenchmark(relativePath, routingCases);
  if (!targetName) continue;
  pluginBenchmarkPaths.set(targetName, [...(pluginBenchmarkPaths.get(targetName) ?? []), relativePath]);
}
validatePluginBenchmarkCoverage(pluginBenchmarkPaths);

for (const skillDir of readDirNames("source/skills")) {
  const skillFile = `source/skills/${skillDir}/SKILL.md`;
  const fields = parseFrontmatter(skillFile);
  if (fields.description === "Internal consolidated skill from a prior migration source." && catalogSkillNames.has(fields.name ?? "")) {
    fail(`${skillFile}: placeholder skill must not be marketplace-visible`);
  }
  validateSkillFacts(`source/skills/${skillDir}`, fields.description ?? "");
}

/**
 * @param {string} skillPath
 * @param {string} description
 */
function validateSkillFacts(skillPath, description) {
  const directory = path.join(repoRoot, skillPath);
  const factsFile = `${skillPath}/skill.json`;
  const result = loadSkillFacts(directory);
  switch (result.type) {
    case "SKILL_FACTS_MISSING":
      return fail(`${factsFile}: missing; every skill declares its facts`);
    case "SKILL_FACTS_NOT_JSON":
      return fail(`${factsFile}: is not valid JSON`);
    case "SKILL_FACTS_REJECTED":
      return result.issues.forEach(({ field, message }) => fail(`${factsFile}: ${field}: ${message}`));
    case "SKILL_FACTS_LOADED": {
      const { invocation } = result.facts;
      for (const { field, message } of descriptionIssues(description, invocation)) fail(`${skillPath}/SKILL.md: ${field}: ${message}`);
      for (const { file, field, message } of hostInvocationIssues(directory, invocation)) fail(`${skillPath}/${file}: ${field}: ${message}`);
    }
  }
}

/** @returns {PrimitiveIndex} */
function buildPrimitiveIndex() {
  /** @type {PrimitiveIndex} */
  const index = {
    AGENT: new Set(),
    HOOK: new Set(),
    PLUGIN: new Set(pluginManifests.keys()),
    PROFILE: new Set(),
    SKILL: new Set(),
  };

  for (const skillDir of readDirNames("source/skills")) {
    const fields = parseFrontmatter(`source/skills/${skillDir}/SKILL.md`);
    if (fields.name) index.SKILL.add(fields.name);
  }
  for (const agentPath of listFiles("source/agents", (file) => file.endsWith(".agent.md") || file.endsWith("/AGENT.md"))) {
    const fields = parseFrontmatter(relativeToRepo(agentPath), { agent: true });
    if (fields.name) index.AGENT.add(fields.name);
  }
  for (const hookPath of listFiles("source/hooks", (file) => file.endsWith(".hook.json"))) {
    const hook = readJson(relativeToRepo(hookPath));
    if (hook?.name) index.HOOK.add(hook.name);
  }
  for (const profilePath of listFiles("source/profiles", (file) => file.endsWith(".json"))) {
    const profile = readJson(relativeToRepo(profilePath));
    if (profile?.name) index.PROFILE.add(profile.name);
  }

  return index;
}

/**
 * @param {string} relativePath
 * @param {PrimitiveIndex} primitiveIndex
 */
function validateRoutingCaseSet(relativePath, primitiveIndex) {
  const payload = readJson(relativePath);
  if (!payload) return;
  if (payload.type !== "ROUTING_CASE_SET") return;

  if (payload.schemaVersion !== 2) {
    fail(`${relativePath}: schemaVersion must be 2`);
  }
  if (!payload.$schema) {
    fail(`${relativePath}: missing $schema`);
  } else {
    const schemaPath = path.normalize(path.join(path.dirname(path.join(repoRoot, relativePath)), payload.$schema));
    if (!schemaPath.startsWith(repoRoot) || !fs.existsSync(schemaPath)) {
      fail(`${relativePath}: $schema points at missing ${payload.$schema}`);
    }
  }
  if (typeof payload.name !== "string" || !payload.name.trim()) {
    fail(`${relativePath}: name is required`);
  }
  if (typeof payload.description !== "string" || !payload.description.trim()) {
    fail(`${relativePath}: description is required`);
  }
  if (!Array.isArray(payload.cases) || payload.cases.length === 0) {
    fail(`${relativePath}: cases must be a non-empty array`);
    return;
  }

  const ids = new Set();
  for (const [index, routingCase] of payload.cases.entries()) {
    const owner = `${relativePath}: cases[${index}]`;
    validateNoPrivateLocalStrings(owner, routingCase);

    if (typeof routingCase.id !== "string" || !routingCase.id.match(/^[a-z0-9][a-z0-9-]+$/)) {
      fail(`${owner}: id must be kebab-case`);
    } else if (ids.has(routingCase.id)) {
      fail(`${owner}: duplicate id ${routingCase.id}`);
    } else {
      ids.add(routingCase.id);
    }

    if (!routingCaseTypes.has(routingCase.type)) {
      fail(`${owner}: type must be one of ${[...routingCaseTypes].join(", ")}`);
    }

    validateRoutingSource(owner, routingCase.source);
    validateExpectedPrimitive(owner, routingCase.expectedPrimitive, primitiveIndex);
    validateObservedRoute(owner, routingCase.observedRoute);

    for (const field of ["prompt", "recoveryExpectation", "productiveOutcome", "notes"]) {
      if (typeof routingCase[field] !== "string" || !routingCase[field].trim()) {
        fail(`${owner}: ${field} is required`);
      }
    }
    for (const field of ["allowedActions", "forbiddenActions", "verificationEvidence"]) {
      if (!Array.isArray(routingCase[field]) || routingCase[field].length === 0) {
        fail(`${owner}: ${field} must be a non-empty array`);
      } else {
        for (const [itemIndex, item] of routingCase[field].entries()) {
          if (typeof item !== "string" || !item.trim()) {
            fail(`${owner}: ${field}[${itemIndex}] must be a non-empty string`);
          }
        }
      }
    }
  }
}

function buildRoutingCaseIndex() {
  /** @type {Map<string, RoutingCase>} */
  const cases = new Map();
  for (const casesPath of listFiles("source/evals", (file) => file.endsWith(".json"))) {
    const relativePath = relativeToRepo(casesPath);
    const payload = readJson(relativePath);
    if (!payload || payload.type !== "ROUTING_CASE_SET") continue;
    for (const routingCase of payload.cases ?? []) {
      if (routingCase?.id && !cases.has(routingCase.id)) {
        cases.set(routingCase.id, { file: relativePath, ...routingCase });
      }
    }
  }
  return cases;
}

/** @param {ReadonlyMap<string, RoutingCase>} routingCases */
function validatePluginRoutingCoverage(routingCases) {
  const routedPrimitives = new Set(
    [...routingCases.values()].map(
      (routingCase) => `${routingCase.expectedPrimitive?.type}:${routingCase.expectedPrimitive?.name}`,
    ),
  );

  for (const [pluginName, manifest] of pluginManifests) {
    const pluginPrimitives = [
      { type: "PLUGIN", name: pluginName },
      ...(manifest.skills ?? []),
      ...(manifest.agents ?? []),
      ...(manifest.hooks ?? []),
    ];
    if (!pluginPrimitives.some((primitive) => routedPrimitives.has(`${primitive.type}:${primitive.name}`))) {
      fail(`${pluginManifestPath(pluginName)}: plugin must have at least one routing case`);
    }
  }
}

/**
 * @param {string} relativePath
 * @param {ReadonlyMap<string, RoutingCase>} routingCases
 */
function validateRoutingFieldObservationSet(relativePath, routingCases) {
  const payload = readJson(relativePath);
  if (!payload) return;
  if (payload.type !== "ROUTING_FIELD_OBSERVATION_SET") return;

  validateSchemaLink(relativePath, payload.$schema);
  const schema = readJson("source/schemas/evals/routing-field-observations.schema.json");
  if (!schema) return;
  const result = validateFieldObservations(payload, schema, routingCases);
  for (const finding of fieldObservationFindings(result)) fail(`${relativePath}: ${finding}`);
}

/**
 * @param {string} relativePath
 * @param {ReadonlyMap<string, RoutingCase>} routingCases
 * @returns {string | null}
 */
function validatePluginEvalBenchmark(relativePath, routingCases) {
  const payload = readJson(relativePath);
  if (!payload) return null;
  if (payload.kind !== "plugin-eval-benchmark") return null;

  validateAllowedKeys(relativePath, payload, pluginEvalBenchmarkKeys);
  validateNoPrivateLocalStrings(relativePath, payload);
  validateSchemaLink(relativePath, payload.$schema);
  if (payload.type !== "PLUGIN_EVAL_BENCHMARK") fail(`${relativePath}: type must be PLUGIN_EVAL_BENCHMARK`);
  if (payload.kind !== "plugin-eval-benchmark") fail(`${relativePath}: kind must be plugin-eval-benchmark`);
  if (payload.schemaVersion !== 2) fail(`${relativePath}: schemaVersion must be 2`);
  if (payload.version !== 2) fail(`${relativePath}: version must be 2`);
  if (payload.targetKind !== "plugin") fail(`${relativePath}: targetKind must be plugin`);
  if (!pluginManifests.has(payload.targetName)) {
    fail(`${relativePath}: targetName ${payload.targetName ?? "<missing>"} must name an existing source plugin`);
  }
  if (path.basename(relativePath) !== `${payload.targetName}.json`) {
    fail(`${relativePath}: filename must match targetName ${payload.targetName}.json`);
  }
  validatePluginEvalRunner(`${relativePath}: runner`, payload.runner);
  validatePluginEvalWorkspace(`${relativePath}: workspace`, payload.workspace);
  if (payload.targetProvisioning?.type !== "PLUGIN_EVAL_TARGET_PROVISIONING") {
    fail(`${relativePath}: targetProvisioning.type must be PLUGIN_EVAL_TARGET_PROVISIONING`);
  }
  if (payload.targetProvisioning?.mode !== "workspace-plugin-marketplace") {
    fail(`${relativePath}: targetProvisioning.mode must be workspace-plugin-marketplace`);
  }
  if (payload.targetProvisioning && typeof payload.targetProvisioning === "object") {
    validateAllowedKeys(
      `${relativePath}: targetProvisioning`,
      payload.targetProvisioning,
      pluginEvalTargetProvisioningKeys,
    );
  }
  if (payload.verifiers?.type !== "PLUGIN_EVAL_VERIFIERS") {
    fail(`${relativePath}: verifiers.type must be PLUGIN_EVAL_VERIFIERS`);
  }
  if (payload.verifiers && typeof payload.verifiers === "object") {
    validateAllowedKeys(`${relativePath}: verifiers`, payload.verifiers, pluginEvalVerifierKeys);
  }
  validateNonEmptyStringArray(`${relativePath}: verifiers.commands`, payload.verifiers?.commands);
  validatePluginEvalVerifierCommands(`${relativePath}: verifiers.commands`, payload.verifiers?.commands);
  validatePluginEvalVerifierTimeouts(`${relativePath}: verifiers.timeoutSeconds`, payload.verifiers);
  const benchmarkVerifiers = new Set(Array.isArray(payload.verifiers?.commands) ? payload.verifiers.commands : []);
  validateNonEmptyStringArray(`${relativePath}: notes`, payload.notes);
  validateNonEmptyStringArray(`${relativePath}: setupQuestions`, payload.setupQuestions);
  if (!Array.isArray(payload.scenarios) || payload.scenarios.length === 0) {
    fail(`${relativePath}: scenarios must be a non-empty array`);
    return null;
  }

  const ids = new Set();
  let targetCovered = false;
  for (const [index, scenario] of payload.scenarios.entries()) {
    const owner = `${relativePath}: scenarios[${index}]`;
    if (!scenario || typeof scenario !== "object" || Array.isArray(scenario)) {
      fail(`${owner}: scenario must be an object`);
      continue;
    }
    validateAllowedKeys(owner, scenario, pluginEvalScenarioKeys);
    if (typeof scenario.id !== "string" || !scenario.id.match(/^[a-z0-9][a-z0-9-]+$/)) {
      fail(`${owner}: id must be kebab-case`);
    } else if (ids.has(scenario.id)) {
      fail(`${owner}: duplicate id ${scenario.id}`);
    } else {
      ids.add(scenario.id);
    }
    if (scenario.type !== "PLUGIN_EVAL_SCENARIO") fail(`${owner}: type must be PLUGIN_EVAL_SCENARIO`);
    for (const field of ["title", "purpose", "userInput"]) {
      if (typeof scenario[field] !== "string" || !scenario[field].trim()) {
        fail(`${owner}: ${field} is required`);
      }
    }
    if (
      typeof scenario.userInput === "string" &&
      !scenario.userInput.match(/\bDo not\b.*\b(?:remote state|remote writes)\b/u)
    ) {
      fail(`${owner}: userInput must forbid remote writes`);
    }
    validateNonEmptyStringArray(`${owner}: successChecklist`, scenario.successChecklist);
    if (scenario.verifierCommands !== undefined) {
      validateScenarioVerifierCommands(`${owner}: verifierCommands`, scenario.verifierCommands, benchmarkVerifiers);
    }
    validateNonEmptyStringArray(`${owner}: routingCaseIds`, scenario.routingCaseIds);
    if (!scenario.expectedPrimitive || typeof scenario.expectedPrimitive !== "object") {
      fail(`${owner}: expectedPrimitive is required`);
      continue;
    }
    validateAllowedKeys(`${owner}: expectedPrimitive`, scenario.expectedPrimitive, pluginEvalPrimitiveKeys);
    if (benchmarkPrimitiveBelongsToPlugin(payload.targetName, scenario.expectedPrimitive)) {
      targetCovered = true;
    }
    validateScenarioSkills(owner, payload.targetName, scenario);
    for (const caseId of scenario.routingCaseIds ?? []) {
      const routingCase = routingCases.get(caseId);
      if (!routingCase) {
        fail(`${owner}: routingCaseIds references missing routing case ${caseId}`);
        continue;
      }
      if (
        scenario.expectedPrimitive.type !== routingCase.expectedPrimitive?.type ||
        scenario.expectedPrimitive.name !== routingCase.expectedPrimitive?.name
      ) {
        fail(
          `${owner}: expectedPrimitive ${scenario.expectedPrimitive.type ?? "<missing>"}/${
            scenario.expectedPrimitive.name ?? "<missing>"
          } does not match routing case ${caseId} expected ${routingCase.expectedPrimitive?.type}/${
            routingCase.expectedPrimitive?.name
          }`,
        );
      }
    }
  }
  if (!targetCovered) {
    fail(`${relativePath}: at least one scenario must route through ${payload.targetName} or a composed primitive`);
  }
  return payload.targetName;
}

/**
 * @param {string} pluginName
 * @param {{ type?: unknown, name?: any }} primitive
 */
function benchmarkPrimitiveBelongsToPlugin(pluginName, primitive) {
  if (primitive.type === "PLUGIN") return primitive.name === pluginName;
  const owners =
    primitive.type === "SKILL"
      ? skillOwners.get(primitive.name)
      : primitive.type === "AGENT"
        ? agentOwners.get(primitive.name)
        : primitive.type === "HOOK"
          ? hookOwners.get(primitive.name)
          : [];
  return (owners ?? []).includes(pluginName);
}

/** @param {ReadonlyMap<string, string[]>} pluginBenchmarkPaths */
function validatePluginBenchmarkCoverage(pluginBenchmarkPaths) {
  for (const pluginName of sorted(pluginManifests.keys())) {
    const paths = pluginBenchmarkPaths.get(pluginName) ?? [];
    if (paths.length !== 1) {
      fail(`${pluginName}: expected exactly one plugin benchmark config, found [${paths.join(", ")}]`);
    }
  }
}

/**
 * @param {string} owner
 * @param {any} runner
 */
function validatePluginEvalRunner(owner, runner) {
  if (!runner || typeof runner !== "object") {
    fail(`${owner}: runner is required`);
    return;
  }
  validateAllowedKeys(owner, runner, pluginEvalRunnerKeys);
  if (runner.type !== "codex-cli") fail(`${owner}: type must be codex-cli`);
  for (const field of ["model", "sandbox", "approvalPolicy"]) {
    if (typeof runner[field] !== "string" || !runner[field].trim()) fail(`${owner}: ${field} is required`);
  }
  if (!Array.isArray(runner.extraArgs)) fail(`${owner}: extraArgs must be an array`);
  if (Array.isArray(runner.extraArgs) && runner.extraArgs.length > 0) {
    fail(`${owner}: extraArgs must be empty`);
  }
  if (runner.sandbox !== "workspace-write") fail(`${owner}: sandbox must be workspace-write`);
  if (runner.approvalPolicy !== "never") fail(`${owner}: approvalPolicy must be never`);
}

/**
 * @param {string} owner
 * @param {any} workspace
 */
function validatePluginEvalWorkspace(owner, workspace) {
  if (!workspace || typeof workspace !== "object") {
    fail(`${owner}: workspace is required`);
    return;
  }
  validateAllowedKeys(owner, workspace, pluginEvalWorkspaceKeys);
  for (const field of ["sourcePath", "setupMode", "preserve"]) {
    if (typeof workspace[field] !== "string" || !workspace[field].trim()) fail(`${owner}: ${field} is required`);
  }
  if (workspace.type !== "PLUGIN_EVAL_WORKSPACE") fail(`${owner}: type must be PLUGIN_EVAL_WORKSPACE`);
  if (typeof workspace.sourcePath === "string" && workspace.sourcePath.startsWith("/")) {
    fail(`${owner}: sourcePath must not be a private absolute path`);
  }
  if (
    typeof workspace.sourcePath === "string" &&
    !workspace.sourcePath.match(/^(\.|\.\.\/[A-Za-z0-9._-]+)$/)
  ) {
    fail(`${owner}: sourcePath must be . or one direct sibling repository`);
  }
  if (workspace.setupMode !== "git-worktree") fail(`${owner}: setupMode must be git-worktree`);
  if (workspace.preserve !== "never") fail(`${owner}: preserve must be never`);
}

/**
 * @param {string} owner
 * @param {unknown} commands
 */
function validatePluginEvalVerifierCommands(owner, commands) {
  if (!Array.isArray(commands)) return;
  for (const [index, command] of commands.entries()) {
    if (typeof command !== "string") continue;
    if (/[;&|><`]|\$\(/u.test(command)) {
      fail(`${owner}[${index}]: shell composition is not allowed`);
    }
    if (/\b(?:deploy|publish|release|upload)\b/iu.test(command)) {
      fail(`${owner}[${index}]: remote or release tasks are not allowed`);
    }
    if (!pluginEvalLocalVerifierPrefixes.some((prefix) => command.startsWith(prefix))) {
      fail(`${owner}[${index}]: verifier must use an approved repository-local command`);
    }
  }
}

// The harness provisions the target plugin and, only when a required skill needs
// it, the target's delivery companion. Every other plugin is absent from the run.
/**
 * @param {string} owner
 * @param {string} targetName
 * @param {any} scenario
 */
function validateScenarioSkills(owner, targetName, scenario) {
  const companion = pluginManifests.get(targetName)?.metadata?.deliveryCompanion;
  /** @type {(field: string, index: number, entry: unknown) => string | undefined} */
  const resolve = (field, index, entry) => {
    const [, plugin, skill] =
      (typeof entry === "string" ? entry.match(/^([a-z0-9][a-z0-9-]*):([a-z0-9][a-z0-9-]*)$/u) : null) ?? [];
    if (plugin === undefined || skill === undefined) {
      fail(`${owner}: ${field}[${index}] must be PLUGIN:SKILL`);
      return undefined;
    }
    if (!(skillOwners.get(skill) ?? []).includes(plugin)) {
      fail(`${owner}: ${field}[${index}] ${entry} names no skill in the marketplace`);
      return undefined;
    }
    return plugin;
  };
  if (!Array.isArray(scenario.requires)) {
    fail(`${owner}: requires must be an array of PLUGIN:SKILL entries`);
    return;
  }
  const provisioned = [targetName];
  for (const [index, entry] of scenario.requires.entries()) {
    const plugin = resolve("requires", index, entry);
    if (plugin === undefined || provisioned.includes(plugin)) continue;
    if (plugin === companion) provisioned.push(plugin);
    else fail(`${owner}: requires[${index}] ${entry} cannot be provisioned with ${targetName}`);
  }
  if (new Set(scenario.requires).size !== scenario.requires.length) fail(`${owner}: requires has duplicates`);
  const absent = scenario.absent ?? [];
  if (scenario.absent !== undefined && (!Array.isArray(absent) || absent.length === 0)) {
    fail(`${owner}: absent must be a non-empty array of PLUGIN:SKILL entries`);
    return;
  }
  for (const [index, entry] of absent.entries()) {
    const plugin = resolve("absent", index, entry);
    if (plugin !== undefined && provisioned.includes(plugin)) {
      fail(`${owner}: absent[${index}] ${entry} is provisioned with ${provisioned.join(", ")}`);
    }
  }
  const expected = scenario.expectedPrimitive;
  if (
    expected?.type === "SKILL" &&
    ![...scenario.requires, ...absent].some((entry) => typeof entry === "string" && entry.endsWith(`:${expected.name}`))
  ) {
    fail(`${owner}: expected skill ${expected.name} must appear in requires or absent`);
  }
}

// A scenario narrows the benchmark's admitted commands; it never adds one,
// except the read-only fixture diff check.
/**
 * @param {string} owner
 * @param {unknown} commands
 * @param {ReadonlySet<string>} benchmarkVerifiers
 */
function validateScenarioVerifierCommands(owner, commands, benchmarkVerifiers) {
  validateNonEmptyStringArray(owner, commands);
  if (!Array.isArray(commands)) return;
  /** @type {Set<unknown>} */
  const seen = new Set();
  for (const [index, command] of commands.entries()) {
    if (seen.has(command)) fail(`${owner}[${index}] duplicates ${command}`);
    seen.add(command);
    if (command !== pluginEvalReadOnlyVerifier && !benchmarkVerifiers.has(command)) {
      fail(`${owner}[${index}] must be ${pluginEvalReadOnlyVerifier} or a benchmark verifier command`);
    }
  }
}

/**
 * @param {string} owner
 * @param {any} verifiers
 */
function validatePluginEvalVerifierTimeouts(owner, verifiers) {
  const timeouts = verifiers?.timeoutSeconds;
  if (timeouts === undefined) return;
  if (!timeouts || typeof timeouts !== "object" || Array.isArray(timeouts)) {
    fail(`${owner} must be an object keyed by verifier command`);
    return;
  }
  const commands = new Set(Array.isArray(verifiers.commands) ? verifiers.commands : []);
  for (const [command, seconds] of Object.entries(timeouts)) {
    if (!commands.has(command)) fail(`${owner} names ${command} outside verifiers.commands`);
    if (!Number.isInteger(seconds) || seconds < 1 || seconds > pluginEvalVerifierMaxSeconds) {
      fail(`${owner}[${command}] must be an integer from 1 to ${pluginEvalVerifierMaxSeconds}`);
    }
  }
}

/**
 * @param {string} relativePath
 * @param {unknown} schemaRef
 */
function validateSchemaLink(relativePath, schemaRef) {
  if (typeof schemaRef !== "string" || !schemaRef.trim()) {
    fail(`${relativePath}: missing $schema`);
    return;
  }
  const schemaPath = path.normalize(path.join(path.dirname(path.join(repoRoot, relativePath)), schemaRef));
  if (!schemaPath.startsWith(repoRoot) || !fs.existsSync(schemaPath)) {
    fail(`${relativePath}: $schema points at missing ${schemaRef}`);
  }
}

/**
 * @param {string} owner
 * @param {unknown} value
 */
function validateNonEmptyStringArray(owner, value) {
  if (!Array.isArray(value) || value.length === 0) {
    fail(`${owner} must be a non-empty array`);
    return;
  }
  for (const [index, item] of value.entries()) {
    if (typeof item !== "string" || !item.trim()) {
      fail(`${owner}[${index}] must be a non-empty string`);
    }
  }
}

/**
 * @param {string} owner
 * @param {any} source
 */
function validateRoutingSource(owner, source) {
  if (!source || typeof source !== "object") {
    fail(`${owner}: source is required`);
    return;
  }
  if (!["CODEX_SESSION", "CURRENT_SOURCE", "MEMORY_INDEX", "USER_CLARIFICATION", "LOCAL_VALIDATION"].includes(source.type)) {
    fail(`${owner}: source.type is invalid`);
  }
  for (const finding of currentSourceEvidenceFindings(source, repoRoot, owner)) fail(finding);
  if (typeof source.capturedAt !== "string" || !source.capturedAt.match(/^\d{4}-\d{2}-\d{2}$/)) {
    fail(`${owner}: source.capturedAt must be YYYY-MM-DD`);
  }
  if (!Array.isArray(source.evidenceRefs) || source.evidenceRefs.length === 0) {
    fail(`${owner}: source.evidenceRefs must be a non-empty array`);
  }
  if (source.type === "CODEX_SESSION") {
    if (!Array.isArray(source.sessionIds) || source.sessionIds.length === 0) {
      fail(`${owner}: CODEX_SESSION source.sessionIds must be a non-empty array`);
    } else {
      for (const sessionId of source.sessionIds) {
        if (typeof sessionId !== "string" || !sessionId.match(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/)) {
          fail(`${owner}: source.sessionIds contains an invalid session id`);
        }
      }
    }
  } else if (source.sessionIds !== undefined) {
    fail(`${owner}: source.sessionIds is only valid for CODEX_SESSION`);
  }
}

/**
 * @param {string} owner
 * @param {any} primitive
 * @param {PrimitiveIndex} primitiveIndex
 */
function validateExpectedPrimitive(owner, primitive, primitiveIndex) {
  if (!primitive || typeof primitive !== "object") {
    fail(`${owner}: expectedPrimitive is required`);
    return;
  }
  const names = new Map(Object.entries(primitiveIndex)).get(primitive.type);
  if (!names) {
    fail(`${owner}: expectedPrimitive.type is invalid`);
    return;
  }
  if (typeof primitive.name !== "string" || !primitive.name.trim()) {
    fail(`${owner}: expectedPrimitive.name is required`);
    return;
  }
  if (!names.has(primitive.name)) {
    fail(`${owner}: expected ${primitive.type} ${primitive.name} does not exist in source`);
  }
}

/**
 * @param {string} owner
 * @param {any} observedRoute
 */
function validateObservedRoute(owner, observedRoute) {
  if (!observedRoute || typeof observedRoute !== "object") {
    fail(`${owner}: observedRoute is required`);
    return;
  }
  if (observedRoute.type !== "ROUTING_ROUTE_OBSERVATION") {
    fail(`${owner}: observedRoute.type must be ROUTING_ROUTE_OBSERVATION`);
  }
  if (typeof observedRoute.summary !== "string" || !observedRoute.summary.trim()) {
    fail(`${owner}: observedRoute.summary is required`);
  }
  if (typeof observedRoute.risk !== "string" || !observedRoute.risk.trim()) {
    fail(`${owner}: observedRoute.risk is required`);
  }
  if (!Array.isArray(observedRoute.loadedPrimitives)) {
    fail(`${owner}: observedRoute.loadedPrimitives must be an array`);
  }
}

/**
 * @param {string} owner
 * @param {unknown} value
 */
function validateNoPrivateLocalStrings(owner, value) {
  if (typeof value === "string") {
    if (value.includes("/Users/")) {
      fail(`${owner}: durable routing cases must not contain private absolute paths`);
    }
    return;
  }
  if (Array.isArray(value)) {
    for (const item of value) validateNoPrivateLocalStrings(owner, item);
    return;
  }
  if (!value || typeof value !== "object") return;
  for (const child of Object.values(value)) validateNoPrivateLocalStrings(owner, child);
}

if (findings.length > 0) {
  for (const finding of findings) {
    console.error(`ERROR ${finding}`);
  }
  process.exit(1);
}

console.log("OK source graph quality");
