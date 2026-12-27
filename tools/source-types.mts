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

export type Composition = { [Field in PrimitiveField]?: Reference[] };

export interface PluginMetadata {
  workstream: string;
  role: 'default' | 'specialty' | 'advanced';
  scope: string;
  dailyDriver: string;
  notFor: string;
  deliveryCompanion?: string;
}

export interface PluginManifest extends Composition {
  name: string;
  description: string;
  version: string;
  metadata: PluginMetadata;
  interface?: Record<string, unknown>;
  codexMcpServers?: string;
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

export type HookDefinition = Reference;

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

export interface CurrentSource {
  type: string;
  evidenceRefs?: unknown;
}

export interface RoutingCase {
  id: string;
  file: string;
  source: CurrentSource;
  expectedPrimitive: { type: string; name: string };
  allowedActions: string[];
  verificationEvidence: string[];
  forbiddenActions: string[];
}
