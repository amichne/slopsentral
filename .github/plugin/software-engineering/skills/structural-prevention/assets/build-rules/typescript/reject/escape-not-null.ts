import type { Limit } from "./limits.js";

export function forced(limit: Limit | undefined): Limit {
  return limit!;
}
