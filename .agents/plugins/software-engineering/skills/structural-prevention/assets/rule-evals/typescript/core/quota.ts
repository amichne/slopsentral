/** The caller gives the time, so the same input always has the same result. */
export interface Window {
  readonly startedAt: number;
  readonly length: number;
}

export type Admission =
  | { readonly kind: "open"; readonly remaining: number }
  | { readonly kind: "closed"; readonly since: number };

export function admit(window: Window, now: number): Admission {
  const end = window.startedAt + window.length;
  return now < end ? { kind: "open", remaining: end - now } : { kind: "closed", since: now - end };
}
