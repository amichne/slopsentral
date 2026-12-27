import { Limit } from "./limits.js";

export function dropped(): void {
  Limit.parse(1);
}
