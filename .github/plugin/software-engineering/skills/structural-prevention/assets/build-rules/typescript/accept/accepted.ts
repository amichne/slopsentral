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

export function resultsNoReaderNeeds(seen: Map<string, number>, raws: number[], sink?: (raw: number) => number): Parsed[] {
  seen.set("first", 1);
  sink?.(1);
  raws.forEach((raw) => raws.push(raw));
  return raws.map((raw) => Limit.parse(raw));
}
