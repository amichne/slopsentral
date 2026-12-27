import { take } from "./limits.js";

export function loose(raw: any): number {
  return take(raw);
}
