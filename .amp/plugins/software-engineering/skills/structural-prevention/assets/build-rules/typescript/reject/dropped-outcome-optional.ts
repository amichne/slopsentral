import { Limit } from "./limits.js";

declare const parse: typeof Limit.parse | undefined;

export function drop(): void {
  parse?.(1);
}
