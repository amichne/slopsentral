import { take, type Limit } from "./limits.js";

export function lostBound(limit: Limit): number | undefined {
  try {
    return take(limit);
  } catch (error) {
    return undefined;
  }
}
