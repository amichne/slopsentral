import type { Limit } from "./limits.js";

export function asserted(raw: unknown): Limit {
  return raw as Limit;
}
