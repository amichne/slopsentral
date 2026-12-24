import type { Parsed } from "./limits.js";

export function missing(parsed: Parsed): number {
  switch (parsed.kind) {
    case "accepted":
      return 1;
  }
}
