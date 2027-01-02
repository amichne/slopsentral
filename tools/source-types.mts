// Shapes of the authored source JSON. `validate-source-graph.mjs` checks the files against them.

export type PrimitiveType = 'SKILL' | 'AGENT' | 'HOOK' | 'INSTRUCTION' | 'RESOURCE';
export type PrimitiveField = 'skills' | 'agents' | 'hooks' | 'instructions' | 'resources';

export interface SourceLocation {
  type: string;
  path: string;
}

export interface Reference {
  type: PrimitiveType;
  name: string;
  path: string;
  source: SourceLocation;
  dependsOn?: Reference[];
}

// The entry of a skill in the plugin that owns it. xchg owns the shape of `presentation`, and refuses another one.
export interface SkillEntry extends Reference {
  presentation?: unknown;
}

export type Composition = { [Field in PrimitiveField]?: Reference[] };

// `source/schemas/primitives/skill-facts.schema.json` owns the shape of `skill.json`.
export type SkillInvocation = 'IMPLICIT' | 'EXPLICIT_ONLY';

export interface GovernedActionFact {
  readonly action: 'EDIT' | 'COMMAND';
  readonly pattern: string;
  readonly example: string;
}

export interface SkillFacts {
  readonly type: 'SKILL_FACTS';
  readonly schemaVersion: 1;
  readonly invocation: SkillInvocation;
  readonly governs: readonly GovernedActionFact[];
}

export interface SkillFactsIssue {
  readonly field: string;
  readonly message: string;
}

export type SkillFactsResult =
  | { readonly type: 'SKILL_FACTS_LOADED'; readonly facts: SkillFacts }
  | { readonly type: 'SKILL_FACTS_MISSING' }
  | { readonly type: 'SKILL_FACTS_NOT_JSON' }
  | { readonly type: 'SKILL_FACTS_REJECTED'; readonly issues: readonly SkillFactsIssue[] };

export interface PluginMetadata {
  workstream: string;
  role: 'default' | 'specialty' | 'advanced';
  scope: string;
  dailyDriver: string;
  notFor: string;
  deliveryCompanion?: string;
}

// The validator rejects every other key of a `plugin.json`.
export interface PluginManifest extends Composition {
  skills?: SkillEntry[];
  type: string;
  schemaVersion: number;
  name: string;
  description: string;
  version: string;
  metadata: PluginMetadata;
  homepage: string;
  // xchg owns the shape of this value, and refuses another one.
  presentation: unknown;
  adapters?: unknown;
}

export interface MarketplacePlugin {
  name: string;
  description: string;
  tags?: string[];
  plugin: { name: string; version: string; source: SourceLocation };
}

export interface Marketplace extends Composition {
  name: string;
  description: string;
  owner: { name: string };
  plugins: MarketplacePlugin[];
  adapters?: unknown;
  externalMarketplaces?: unknown[];
}

// The content of a `*.hook.json` file. xchg owns the shape of `bindings`, and refuses another one.
// The source gate reads only the fields that Slopsentral has a policy for.
export interface HookDefinition {
  type: 'HOOK';
  name: string;
  source: SourceLocation;
  bindings: { type: 'HOOK_BINDINGS'; schemaVersion: number; bindings: HookBinding[] };
  dependsOn?: Reference[];
}

export interface HookBinding {
  event: string;
  command: string;
  sources?: { type: string; names?: string[] };
  [field: string]: unknown;
}

// The composition audit needs only these fields of a profile.
export interface ProfileSelection {
  name: string;
  plugins: string[];
  hooks?: Reference[];
  hookPolicy?: { mode: string };
}

export interface Catalog {
  marketplace: Marketplace;
  plugins: (PluginManifest & { directoryName: string; files: string[] })[];
  profiles: ProfileSelection[];
  definitions: Map<string, HookDefinition>;
  contents: Map<string, string>;
}
