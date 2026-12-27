enum Kind {
  Accepted,
  Rejected,
}

declare function parse(raw: number): { kind: Kind.Accepted; value: number } | { kind: Kind.Rejected };

export function drop(): void {
  parse(1);
}
