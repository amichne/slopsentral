import type { Window } from "./quota.js";

export function age(window: Window): number {
  return Date.now() - window.startedAt;
}
