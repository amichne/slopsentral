import { Limit, Millis, take, type Parsed } from "./limits.js";

export function oneWayIn(): Parsed {
  return Limit.parse(1);
}

export function everyCaseNamed(parsed: Parsed): number {
  switch (parsed.kind) {
    case "accepted":
      return take(parsed.limit);
    case "rejected":
      return Millis.zero.value;
  }
}
