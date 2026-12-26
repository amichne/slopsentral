import { take, type Limit } from "./limits.js";

export function lost(limit: Limit): number | undefined {
  try {
    return take(limit);
  } catch {
    return undefined;
  }
}
