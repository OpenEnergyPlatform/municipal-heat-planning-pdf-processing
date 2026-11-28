/* What a Save will write, said before the click (owner request 2026-11-27, point 8 of the review of that day): the line
   under the button, made from the answer of the server's own check of the same edit. Pure: the page puts the words to it. */

export type SaveLine =
  | { kind: 'nothing' }
  | { kind: 'writes'; added: number; edited: number; removed: number }
  | { kind: 'blocked'; problems: number }
  | { kind: 'syntax'; key: string; line: number; column: number };

/* the line of a data file from the answer of POST /api/data/check */
export function lineOfData(r: any): SaveLine {
  if (!r || !r.ok) return { kind: 'blocked', problems: ((r && r.problems) || []).length };
  if (!r.changed) return { kind: 'nothing' };
  return { kind: 'writes', added: (r.added || []).length, edited: (r.edited || []).length, removed: (r.removed || []).length };
}

type Group = Record<string, unknown>;
const text = (v: unknown) => JSON.stringify(v);

/* how many entries of the three groups of the sources file are added, changed and removed against the saved ones */
export function countChanges(before: Record<string, Group>, after: Record<string, Group>): { added: number; edited: number; removed: number } {
  let added = 0, edited = 0, removed = 0;
  for (const group of new Set([...Object.keys(before), ...Object.keys(after)])) {
    const a = before[group] || {}, b = after[group] || {};
    for (const key of Object.keys(b)) {
      if (!(key in a)) added++;
      else if (text(a[key]) !== text(b[key])) edited++;
    }
    for (const key of Object.keys(a)) if (!(key in b)) removed++;
  }
  return { added, edited, removed };
}

/* the line of the sources file from the answer of POST /api/sources/check and the entries as saved and as edited */
export function lineOfSources(r: any, before: Record<string, Group>, after: Record<string, Group>): SaveLine {
  const errors = (r && r.errors) || [];
  if (!r || !r.ok || errors.length) return { kind: 'blocked', problems: errors.length };
  if (r.writes === 'unchanged') return { kind: 'nothing' };
  return { kind: 'writes', ...countChanges(before, after) };
}
