import { Limit } from "./limits.js";

export function drop(raws: number[]): void {
  raws.forEach((raw) => {
    return Limit.parse(raw);
  });
}
