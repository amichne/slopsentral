import { take, type Limit } from "./limits.js";

export function jumped(limit: Limit): number {
  try {
    return take(limit);
  } finally {
    return 0;
  }
}
