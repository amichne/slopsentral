import fs from 'node:fs';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import { getAgentDir, getSettingsListTheme, type ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { Container, SettingsList, Text } from '@earendil-works/pi-tui';

export type HookEvent = 'SessionStart' | 'UserPromptSubmit' | 'Stop' | 'PreToolUse';
// The state of a hook before the user records a choice in /hooks.
export type Activation = 'automatic' | 'opt-in';
export interface Hook {
  readonly name: string;
  readonly event: HookEvent;
  readonly command: string;
  readonly timeout: number;
  readonly activation: Activation;
  // PreToolUse only: tested as ^(?:matcher)$ against the Claude Code name of the tool.
  readonly matcher?: string;
}
export interface Adapter {
  readonly plugin: string;
  readonly instructions: readonly string[];
  readonly hooks: readonly Hook[];
}

export type HookSettings =
  | { readonly type: 'ready'; readonly enabled: ReadonlySet<string>; readonly disabled: ReadonlySet<string> }
  | { readonly type: 'failed'; readonly reason: 'HOOK_SETTINGS_INVALID' | 'HOOK_SETTINGS_UNREADABLE' | 'HOOK_SETTINGS_WRITE_FAILED' };
const object = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value);
const settingsPath = () => path.join(getAgentDir(), 'slopsentral-hooks.json');

// The standalone ingress mirrors source/schemas/pi/hooks.schema.json without a consumer dependency.
const hookIds = (ids: unknown): ids is string[] => Array.isArray(ids)
  && ids.every((id: unknown) => typeof id === 'string' && /^[a-z][a-z0-9-]*\/[a-z][a-z0-9-]*$/.test(id))
  && new Set(ids).size === ids.length;
export function parseHookSettings(value: unknown): HookSettings {
  const invalid = { type: 'failed', reason: 'HOOK_SETTINGS_INVALID' } as const;
  if (!object(value)) return invalid;
  const keys = Object.keys(value).sort().join();
  switch (value.schemaVersion) {
    // Version 1 recorded opt-outs when every hook started on; those hooks now start off.
    case 1: return keys === 'disabled,schemaVersion' && hookIds(value.disabled)
      ? { type: 'ready', enabled: new Set(), disabled: new Set() } : invalid;
    // Version 2 recorded the hooks turned on; every hook then started off.
    case 2: return keys === 'enabled,schemaVersion' && hookIds(value.enabled)
      ? { type: 'ready', enabled: new Set(value.enabled), disabled: new Set() } : invalid;
    // Version 3 records each choice; a hook without one keeps its declared activation.
    case 3: return keys === 'disabled,enabled,schemaVersion' && hookIds(value.enabled) && hookIds(value.disabled)
      && !value.enabled.some(id => (value.disabled as string[]).includes(id))
      ? { type: 'ready', enabled: new Set(value.enabled), disabled: new Set(value.disabled) } : invalid;
    default: return invalid;
  }
}

export function active(settings: HookSettings & { type: 'ready' }, id: string, activation: Activation): boolean {
  if (settings.enabled.has(id)) return true;
  if (settings.disabled.has(id)) return false;
  switch (activation) {
    case 'automatic': return true;
    case 'opt-in': return false;
  }
}

export function readHookSettings(): HookSettings {
  let text: string;
  try { text = fs.readFileSync(settingsPath(), 'utf8'); }
  catch (error) {
    return object(error) && error.code === 'ENOENT'
      ? { type: 'ready', enabled: new Set(), disabled: new Set() }
      : { type: 'failed', reason: 'HOOK_SETTINGS_UNREADABLE' };
  }
  let value: unknown;
  try { value = JSON.parse(text); }
  catch { return { type: 'failed', reason: 'HOOK_SETTINGS_INVALID' }; }
  return parseHookSettings(value);
}

function saveChoice(id: string, on: boolean): HookSettings {
  const current = readHookSettings();
  if (current.type === 'failed') return current;
  const enabled = new Set(current.enabled), disabled = new Set(current.disabled);
  if (on) { enabled.add(id); disabled.delete(id); } else { disabled.add(id); enabled.delete(id); }
  const file = settingsPath();
  const temporary = file + '.' + randomUUID() + '.tmp';
  try {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(temporary, JSON.stringify({ schemaVersion: 3, enabled: [...enabled].sort(), disabled: [...disabled].sort() }, null, 2) + '\n', { mode: 0o600, flag: 'wx' });
    fs.renameSync(temporary, file);
  } catch {
    return { type: 'failed', reason: 'HOOK_SETTINGS_WRITE_FAILED' };
  } finally {
    fs.rmSync(temporary, { force: true });
  }
  return { type: 'ready', enabled, disabled };
}

const nativeEvents = {
  SessionStart: 'before_agent_start (session context)',
  UserPromptSubmit: 'before_agent_start (each request)',
  Stop: 'agent_before_settle (completed)',
  PreToolUse: 'tool_call (before each matching tool; context follows its result)',
};
const catalogChannel = 'slopsentral:hooks:catalog';
const ownerChannel = 'slopsentral:hooks:owner';
interface HookChoice {
  readonly id: string;
  readonly activation: Activation;
  readonly description: string;
  readonly changed: () => void;
}

export function registerHookControls(pi: ExtensionAPI, root: string, adapter: Adapter, changed: () => void): void {
  // Every event of one hook shares its name and activation, and so one switch.
  const choices: HookChoice[] = [...new Map(adapter.hooks.map(hook => [hook.name, hook])).values()].map(({ name, activation }) => ({
    id: adapter.plugin + '/' + name,
    activation,
    description: [...new Set(adapter.hooks.filter(hook => hook.name === name).map(hook =>
      `${hook.event} → ${nativeEvents[hook.event]}`)),
      ...new Set(adapter.hooks.filter(hook => hook.name === name).map(hook => hook.command)),
      `Script root: ${root}`].join('\n'),
    changed,
  }));
  // Pi scopes these subscriptions to the extension lifetime, including /reload.
  pi.events.on(catalogChannel, collect => { if (typeof collect === 'function') collect(choices); });
  let claimed = false;
  pi.events.emit(ownerChannel, () => { claimed = true; });
  if (claimed) return;
  pi.events.on(ownerChannel, claim => { if (typeof claim === 'function') claim(); });
  pi.registerCommand('hooks', {
    description: 'Turn Slopsentral hooks on or off and examine their events and scripts',
    handler: async (_args, ctx) => {
      if (!ctx.hasUI) { ctx.ui.notify('Use /hooks in interactive Pi.', 'info'); return; }
      const settings = readHookSettings();
      if (settings.type === 'failed') { ctx.ui.notify(`${settings.reason}: ${settingsPath()}`, 'error'); return; }
      const collected: HookChoice[] = [];
      pi.events.emit(catalogChannel, (entries: readonly HookChoice[]) => { collected.push(...entries); });
      const catalog = new Map(collected.map(choice => [choice.id, choice]));
      if (catalog.size === 0) { ctx.ui.notify('No Slopsentral hooks are loaded.', 'info'); return; }
      await ctx.ui.custom<void>((tui, _theme, _keys, done) => {
        const list = new SettingsList([...catalog.values()].sort((a, b) => a.id.localeCompare(b.id)).map(choice => ({
          id: choice.id, label: choice.id, description: choice.description,
          currentValue: active(settings, choice.id, choice.activation) ? 'on' : 'off', values: ['on', 'off'],
        })), 8, getSettingsListTheme(), (id, value) => {
          const choice = catalog.get(id);
          if (!choice) return;
          const result = saveChoice(id, value === 'on');
          if (result.type === 'failed') {
            list.updateValue(id, value === 'on' ? 'off' : 'on');
            ctx.ui.notify(`${result.reason}: ${settingsPath()}`, 'error');
          } else choice.changed();
          tui.requestRender();
        }, () => done(), { enableSearch: true });
        const container = new class extends Container {
          handleInput(data: string): void { list.handleInput(data); }
        }();
        container.addChild(new Text('Hooks — Enter/Space: on/off · Esc: done\nA hook starts as its plugin declares. Choices apply across Pi sessions.', 1, 1));
        container.addChild(list);
        return container;
      });
    },
  });
}
