import type { Parsed } from "./limits.js";

export function hidden(parsed: Parsed): number {
  switch (parsed.kind) {
    case "accepted":
      return 1;
    default:
      return 0;
  }
}
