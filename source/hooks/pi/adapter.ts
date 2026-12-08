import { spawn } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { getAgentDir, type ExtensionAPI, type ExtensionContext } from '@earendil-works/pi-coding-agent';
import { active, readHookSettings, registerHookControls, type Adapter, type Hook, type HookEvent, type HookSettings } from './controls.ts';
// Shared with Amp; the same rules as the SessionStart injector used by Claude Code and Codex.
import { loadInstructionContext } from './instruction-context.mjs';
export type { Adapter, Hook } from './controls.ts';
export type Result =
  | { readonly type: 'accepted'; readonly context: string }
  | { readonly type: 'blocked'; readonly reason: string }
  | { readonly type: 'failed'; readonly reason: string };
// A tool call as canonical hooks see it: the Claude Code tool name and Pi's own arguments.
export interface ToolCall {
  readonly name: string;
  readonly input: Record<string, unknown>;
}
type PiTool = 'bash' | 'powershell' | 'read' | 'edit' | 'write' | 'grep' | 'find' | 'ls';
const claudeNames: Record<PiTool, string> = {
  bash: 'Bash', powershell: 'PowerShell', read: 'Read', edit: 'Edit', write: 'Write', grep: 'Grep', find: 'Glob', ls: 'LS',
};
const builtin = (name: string): name is PiTool => Object.hasOwn(claudeNames, name);
// A custom tool has no Claude Code name and keeps its own.
export const toolName = (name: string): string => builtin(name) ? claudeNames[name] : name;
export const matches = (hook: Hook, tool: string): boolean => {
  if (hook.matcher === undefined || hook.matcher === '' || hook.matcher === '*') return true;
  try { return new RegExp('^(?:' + hook.matcher + ')$').test(tool); } catch { return false; }
};
const hostData = ['PLUGIN_DATA', 'CLAUDE_PLUGIN_DATA', 'COPILOT_PLUGIN_DATA'];
const inherited = (): NodeJS.ProcessEnv => Object.fromEntries(Object.entries(process.env).filter(([name]) => !hostData.includes(name)));
const limit = 1024 * 1024;
const object = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value);

function privatePython(root: string): { type: 'external' } | { type: 'ready'; executable: string } | { type: 'failed'; reason: string } {
  const packages = path.dirname(path.dirname(root));
  const packageState = path.dirname(packages);
  if (path.basename(packages) !== 'packages' || path.basename(packageState) !== 'slopsentral-setup') return { type: 'external' };
  try {
    const state = path.join(fs.realpathSync(os.homedir()), '.pi', 'slopsentral-hook-runtime');
    const receipt = path.join(state, 'hook-runtime.json');
    const info = fs.lstatSync(receipt);
    if (!info.isFile() || info.size > 64 * 1024 || fs.realpathSync(receipt) !== receipt) return { type: 'failed', reason: 'HOOK_RUNTIME_INVALID' };
    const value: unknown = JSON.parse(fs.readFileSync(receipt, 'utf8'));
    if (!object(value) || Object.keys(value).sort().join() !== 'executable,platform,python,schemaVersion,sha256'
      || value.schemaVersion !== 1 || value.platform !== process.platform + '-' + process.arch || value.python !== '3.12.14'
      || typeof value.executable !== 'string' || typeof value.sha256 !== 'string'
      || !value.executable.startsWith('hook-runtime-3.12.14-' + value.platform + '/')
      || value.executable.split('/').some(part => !part || part === '.' || part === '..')) return { type: 'failed', reason: 'HOOK_RUNTIME_INVALID' };
    const executable = path.join(state, value.executable);
    const executableInfo = fs.statSync(executable);
    if (fs.realpathSync(executable) !== executable || !executableInfo.isFile() || executableInfo.size > 64 * 1024 * 1024
      || !(executableInfo.mode & 0o111)
      || crypto.createHash('sha256').update(fs.readFileSync(executable)).digest('hex') !== value.sha256) return { type: 'failed', reason: 'HOOK_RUNTIME_CHANGED' };
    return { type: 'ready', executable };
  } catch { return { type: 'failed', reason: 'HOOK_RUNTIME_UNAVAILABLE' }; }
}

export function decode(text: string): Result {
  let value: unknown;
  try { value = JSON.parse(text); } catch { return { type: 'failed', reason: 'HOOK_INVALID_JSON' }; }
  if (!object(value) || Object.keys(value).some(k => !['decision', 'reason', 'hookSpecificOutput', 'systemMessage'].includes(k)))
    return { type: 'failed', reason: 'HOOK_INVALID_RESPONSE' };
  if (value.decision !== undefined) {
    return value.decision === 'block' && typeof value.reason === 'string' && value.reason.trim()
      ? { type: 'blocked', reason: value.reason }
      : { type: 'failed', reason: 'HOOK_INVALID_DECISION' };
  }
  const output = value.hookSpecificOutput;
  if (object(output) && output.permissionDecision !== undefined) {
    return Object.keys(output).every(k => ['hookEventName', 'permissionDecision', 'permissionDecisionReason'].includes(k))
      && output.hookEventName === 'PreToolUse' && output.permissionDecision === 'deny'
      && typeof output.permissionDecisionReason === 'string' && output.permissionDecisionReason.trim()
      ? { type: 'blocked', reason: output.permissionDecisionReason }
      : { type: 'failed', reason: 'HOOK_INVALID_DECISION' };
  }
  if (output !== undefined && (!object(output) || typeof output.additionalContext !== 'string'))
    return { type: 'failed', reason: 'HOOK_INVALID_CONTEXT' };
  if (value.systemMessage !== undefined && typeof value.systemMessage !== 'string')
    return { type: 'failed', reason: 'HOOK_INVALID_MESSAGE' };
  return { type: 'accepted', context: [object(output) ? output.additionalContext : '', value.systemMessage ?? ''].filter(Boolean).join('\n') };
}

// The host adapter supplies the legacy wire shape to the canonical hook implementation.
// Neither tool arguments nor model text enter the shell command.
// `data` is the plugin's state directory; `tool` is present for PreToolUse.
export function runHook(hook: Hook, root: string, cwd: string, session: string, signal?: AbortSignal, scopePaths: readonly string[] = [],
  call: { readonly data?: string; readonly tool?: ToolCall | undefined } = {}): Promise<Result> {
  return new Promise(resolve => {
    if (signal?.aborted) { resolve({ type: 'failed', reason: 'HOOK_CANCELLED' }); return; }
    const runtime = privatePython(root);
    if (runtime.type === 'failed') { resolve(runtime); return; }
    const script = /^uv run --locked --script (hooks\/[A-Za-z0-9_.-]+\.py)(?: |$)/.exec(hook.command)?.[1];
    if (runtime.type === 'ready') {
      if (!script) { resolve({ type: 'failed', reason: 'HOOK_RUNTIME_UNSUPPORTED_COMMAND' }); return; }
      let source: string;
      try { source = fs.readFileSync(path.join(root, script), 'utf8'); }
      catch { resolve({ type: 'failed', reason: 'HOOK_SCRIPT_UNAVAILABLE' }); return; }
      if (!/^# dependencies = \[\]$/m.test(source)) { resolve({ type: 'failed', reason: 'HOOK_RUNTIME_UNSUPPORTED_DEPENDENCIES' }); return; }
    }
    const selected = runtime.type === 'ready' ? hook.command.replace(/^uv run --locked --script /, '"$SLOPSENTRAL_PYTHON" -I -B ') : hook.command;
    const command = selected.replace(/\bhooks\/[A-Za-z0-9_.-]+/g, file => '"$PLUGIN_ROOT/' + file + '"');
    const child = spawn('/bin/sh', ['-c', 'exec ' + command], {
      cwd, env: { ...inherited(), PLUGIN_ROOT: root, SLOPSENTRAL_SCOPE_HOME: getAgentDir(),
        // Codex exports the same pair; another host's directory must not leak in from a parent shell.
        ...(call.data ? { PLUGIN_DATA: call.data, CLAUDE_PLUGIN_DATA: call.data } : {}),
        ...(runtime.type === 'ready' ? { SLOPSENTRAL_PYTHON: runtime.executable } : {}) }, detached: true, stdio: ['pipe', 'pipe', 'pipe'],
    });
    let stdout = '', bytes = 0, failure: string | undefined;
    const stop = (reason: string) => {
      failure ??= reason;
      if (child.pid) { try { process.kill(-child.pid, 'SIGKILL'); } catch (error) { if (!object(error) || error.code !== 'ESRCH') child.kill('SIGKILL'); } }
    };
    const abort = () => stop('HOOK_CANCELLED');
    signal?.addEventListener('abort', abort, { once: true });
    const timer = setTimeout(() => stop('HOOK_TIMEOUT'), hook.timeout * 1000);
    const clean = () => { clearTimeout(timer); signal?.removeEventListener('abort', abort); };
    child.on('error', () => { clean(); resolve({ type: 'failed', reason: 'HOOK_UNAVAILABLE' }); });
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', (chunk: string) => { bytes += Buffer.byteLength(chunk); if (bytes > limit) stop('HOOK_OUTPUT_LIMIT'); else stdout += chunk; });
    child.stderr.on('data', (chunk: Buffer) => { bytes += chunk.length; if (bytes > limit) stop('HOOK_OUTPUT_LIMIT'); });
    child.stdin.on('error', () => { /* A process can exit before it reads its input. */ });
    child.on('close', code => {
      clean();
      resolve(failure ? { type: 'failed', reason: failure } : code !== 0
        ? { type: 'failed', reason: `HOOK_EXIT_${code ?? 'SIGNAL'}: ${hook.name}. Examine uv and the hook dependencies.` }
        : decode(stdout));
    });
    child.stdin.end(JSON.stringify({ hook_event_name: hook.event, cwd, session_id: session, source: 'startup', stop_hook_active: false, scope_paths: scopePaths,
      ...(call.tool ? { tool_name: call.tool.name, tool_input: call.tool.input } : {}) }));
  });
}

export function register(pi: ExtensionAPI, root: string, adapter: Adapter): void {
  let sessionState: { type: 'cold' } | { type: 'ready'; context: string; revision: string } = { type: 'cold' };
  let admission: Result = { type: 'accepted', context: '' };
  let repairState: 'available' | 'used' = 'available';
  const scopePaths = new Set<string>();
  // PreToolUse context waits for its tool's result, because a Pi tool_call cannot add context.
  const pending = new Map<string, string>();
  const data = path.join(getAgentDir(), 'slopsentral-hook-data', adapter.plugin);
  registerHookControls(pi, root, adapter, () => { sessionState = { type: 'cold' }; });
  const run = async (event: HookEvent, ctx: ExtensionContext, settings: HookSettings, tool?: ToolCall): Promise<Result> => {
    if (settings.type === 'failed') return settings;
    const context: string[] = [];
    for (const hook of adapter.hooks.filter(h => h.event === event && active(settings, adapter.plugin + '/' + h.name, h.activation)
      && (tool === undefined || matches(h, tool.name)))) {
      const result = await runHook(hook, root, ctx.cwd, ctx.sessionManager.getSessionId(), ctx.signal, [...scopePaths].sort(), { data, tool });
      // A hook the user turned on fails closed. A hook running on its declared default reports
      // its failure instead, so an unavailable runtime cannot stop a session nobody configured.
      if (result.type === 'failed' && !settings.enabled.has(adapter.plugin + '/' + hook.name)) {
        context.push(`Slopsentral ${adapter.plugin}: ${result.reason}`);
        continue;
      }
      if (result.type !== 'accepted') return result;
      if (result.context) context.push(result.context);
    }
    return { type: 'accepted', context: context.join('\n\n') };
  };
  pi.on('session_start', () => {
    scopePaths.clear();
    sessionState = { type: 'cold' };
    admission = { type: 'accepted', context: '' };
    repairState = 'available';
  });
  pi.on('before_agent_start', async (event, ctx) => {
    if (event.messageType === 'user') scopePaths.clear();
    repairState = 'available';
    const settings = readHookSettings();
    const revision = settings.type === 'ready' ? JSON.stringify([[...settings.enabled].sort(), [...settings.disabled].sort()]) : '';
    admission = settings.type === 'failed' ? settings : sessionState.type === 'ready' && sessionState.revision === revision
      ? { type: 'accepted', context: sessionState.context }
      : await run('SessionStart', ctx, settings);
    if (admission.type === 'accepted') sessionState = { type: 'ready', context: admission.context, revision };
    const context = admission.type === 'accepted' ? [admission.context] : [];
    try {
      const loaded = loadInstructionContext(root, [...adapter.instructions]);
      context.push(...loaded.blocks);
      if (loaded.warning) context.push(`Slopsentral ${adapter.plugin}: ${loaded.warning}`);
    } catch {
      admission = { type: 'failed', reason: 'INSTRUCTION_UNAVAILABLE' };
    }
    if (admission.type === 'accepted') {
      admission = await run('UserPromptSubmit', ctx, settings);
      if (admission.type === 'accepted') context.push(admission.context);
    }
    if (admission.type !== 'accepted') context.push(`Slopsentral ${adapter.plugin}: ${admission.reason}`);
    return { systemPrompt: event.systemPrompt + '\n\n' + context.filter(Boolean).join('\n\n') };
  });
  pi.on('tool_call', async (event, ctx) => {
    const settings = readHookSettings();
    if (settings.type === 'failed') return { block: true, reason: settings.reason };
    if (admission.type !== 'accepted') return { block: true, reason: admission.reason };
    const result = await run('PreToolUse', ctx, settings, { name: toolName(event.toolName), input: event.input });
    switch (result.type) {
      case 'blocked': return { block: true, reason: `Slopsentral ${adapter.plugin}: ${result.reason}` };
      // An advisory hook that fails does not stop the tool; its reason follows the result.
      case 'failed': pending.set(event.toolCallId, `Slopsentral ${adapter.plugin}: ${result.reason}`); return undefined;
      case 'accepted': if (result.context) pending.set(event.toolCallId, result.context); return undefined;
    }
  });
  pi.on('tool_result', (event, ctx) => {
    const context = pending.get(event.toolCallId);
    pending.delete(event.toolCallId);
    const content = context === undefined ? undefined : [...event.content, { type: 'text' as const, text: context }];
    // Scope evidence only: no subprocess per tool and no parsing shell commands.
    // Failed writes are still detected by the canonical Git snapshot at settlement.
    if (!event.isError && ['read', 'edit', 'write'].includes(event.toolName)
      && typeof event.input.path === 'string' && event.input.path && !event.input.path.includes('\0')) {
      const file = event.input.path.startsWith('~/') ? path.join(os.homedir(), event.input.path.slice(2)) : event.input.path;
      scopePaths.add(path.resolve(ctx.cwd, file));
    }
    return content === undefined ? undefined : { content };
  });
  pi.on('agent_before_settle', async (event, ctx) => {
    if (event.outcome !== 'completed') return;
    const result = await run('Stop', ctx, readHookSettings());
    const text = result.type === 'accepted' ? result.context : result.reason;
    if (!text) return;
    const repair = result.type === 'blocked' && repairState === 'available';
    if (repair) repairState = 'used';
    const content = result.type === 'accepted' ? text : `Slopsentral ${adapter.plugin}: ${text}`
      + (repair ? '' : '\nUnresolved hook result. No automatic retry remains.');
    return { entries: [...event.entries, { type: 'custom_message', customType: 'slopsentral-' + adapter.plugin, content, display: true }], continue: event.continue || repair };
  });
}
