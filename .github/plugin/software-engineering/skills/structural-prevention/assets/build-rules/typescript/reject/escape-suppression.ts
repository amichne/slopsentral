import { Millis, take } from "./limits.js";

// @ts-expect-error: a suppression hides the swapped value.
export const silenced: number = take(Millis.zero);
