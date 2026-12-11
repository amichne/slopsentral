// Types for instruction-context.mjs, used by the Pi adapter's type check.
export declare const MAX_CONTEXT_CHARS: number;
export declare const MAX_POLICY_BYTES: number;
export declare const MAX_USER_BYTES: number;
export declare const USER_HEADING: string;
export declare const CONTEXT_FILE: string;
export declare class InstructionContextError extends Error {
  readonly code: string;
  constructor(code: string);
}
export declare function userInstructionsPath(env?: NodeJS.ProcessEnv): string | null;
export declare function readUserInstructions(file: string | null): { text: string; warning: string | null };
export declare function loadInstructionContext(
  base: string | URL,
  paths: readonly string[],
  env?: NodeJS.ProcessEnv,
): { blocks: string[]; warning: string | null };
export declare function loadInstructions(base: string | URL, paths: readonly string[]): string[];
