declare function parse(raw: number): { ok: true; value: number } | { ok: false; low: number } | { ok: false; high: number };

export function drop(): void {
  parse(1);
}
