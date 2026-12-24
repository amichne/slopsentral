import { Limit } from "./limits.js";

export function drop(raws: number[]): void {
  raws.forEach((raw) => Limit.parse(raw));
}
