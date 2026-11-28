/* What the Run section of the Flow tab has edited: the rules of the run and the values of this machine, each against the
   value it was loaded with. No import that runs and no words of the page, so node can run it in a test. */
const own = (o: object, k: string) => Object.prototype.hasOwnProperty.call(o, k);
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/* the rules whose value in `cur` is not the one they were loaded with, by name */
export function changedRules(rules: Record<string, any>[], cur: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const r of rules) if (own(cur, r.name) && !same(cur[r.name], r.value)) out[r.name] = cur[r.name];
  return out;
}

/* the values of this machine that were edited away from the one in effect, by name */
export function changedMachine(rows: Record<string, any>[], cur: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const r of rows) if (own(cur, r.name) && !same(cur[r.name], r.in_effect)) out[r.name] = cur[r.name];
  return out;
}
