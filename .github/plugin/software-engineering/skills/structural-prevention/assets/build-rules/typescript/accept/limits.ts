export class Limit {
  readonly #value: number;
  private constructor(value: number) {
    this.#value = value;
  }
  static parse(raw: number): Parsed {
    return raw > 0 ? { kind: "accepted", limit: new Limit(raw) } : { kind: "rejected" };
  }
  get value(): number {
    return this.#value;
  }
}

export class Millis {
  static readonly zero: Millis = new Millis(0);
  readonly #value: number;
  private constructor(value: number) {
    this.#value = value;
  }
  get value(): number {
    return this.#value;
  }
}

export type Parsed = { readonly kind: "accepted"; readonly limit: Limit } | { readonly kind: "rejected" };

export function take(limit: Limit): number {
  return limit.value;
}
