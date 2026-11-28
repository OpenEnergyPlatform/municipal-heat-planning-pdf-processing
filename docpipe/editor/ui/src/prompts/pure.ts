/* The pure part of what the Prompts tab keeps for its columns, its request log and Try: whether a column is folded (kept
   in the browser, which may refuse), which requests a try sends, what the log filters offer. No imports, so that node can
   read it (tests/test_editor_prompts_page.py). */

export interface Fold { get: () => { getItem(k: string): string | null; setItem(k: string, v: string): void } | null }

/* whether the column kept under *key* is folded; a browser that refuses to answer gives "not folded" */
export function readFold(store: Fold['get'], key: string): boolean {
  try { const s = store(); return !!s && s.getItem(key) === '1'; } catch { return false; }
}
/* keep whether the column is folded; a browser that refuses is no reason to stop */
export function writeFold(store: Fold['get'], key: string, folded: boolean): void {
  try { const s = store(); if (s) s.setItem(key, folded ? '1' : '0'); } catch { /* the page works without it */ }
}

/* the requests chosen for a try after the box of *index* was clicked: one that was chosen is let go, one that was not is
   added while there is room for *limit* (the rule try_requests_most) */
export function pickedAfter(picked: number[], index: number, limit: number): number[] {
  if (picked.includes(index)) return picked.filter(i => i !== index);
  return picked.length >= Math.max(limit, 0) ? picked : [...picked, index];
}

export interface StepRow { id: string; label: string; n: number; kinds: string[] }
export interface Option { value: string; label: string; code: string }

/* what the filter by step offers: the step by its name in words (*say* puts the flow's wording into the page's
   language), the kinds of its requests as the code beside it */
export function stepOptions(steps: StepRow[], say: (s: string) => string): Option[] {
  return steps.map(s => ({ value: s.id, label: say(s.label) + ' (' + s.n + ')', code: s.kinds.join(', ') }));
}
/* what the filter by field offers: the field by the name its spec gives it, its address beside it; a field with no name
   is shown by its address alone */
export function fieldOptions(fields: string[], names: Record<string, string>): Option[] {
  return fields.map(f => ({ value: f, label: names[f] || f, code: names[f] ? f : '' }));
}

/* a request by the name of the step that asked it, the field by the name its spec gives it and the dimension by its name
   in words (*coord*), and the kind of the request as the code to put small beside it (only where a step name stands in
   its place). *steps* is {step id: its name in the page's language}. */
export function requestHead(r: any, steps: Record<string, string>, fields: Record<string, string>, coord: (k: string) => string): { name: string; code: string } {
  const step = r.step ? steps[r.step] : '';
  const field = r.parameter ? (fields[r.parameter] || r.parameter) : '';
  return { name: [step || r.kind, field, r.coordinate ? coord(r.coordinate) : ''].filter(Boolean).join(' · '), code: step ? String(r.kind || '') : '' };
}

/* what Save would do to the file of a module's text blocks: the names added, changed and removed against what the file
   held (*origJson*, as the page read it) */
export function tableChanges(origJson: string, table: Record<string, any>): { added: string[]; changed: string[]; removed: string[] } {
  let was: Record<string, any> = {};
  try { was = JSON.parse(origJson || '{}'); } catch { was = {}; }
  const has = (o: Record<string, any>, k: string) => Object.prototype.hasOwnProperty.call(o, k);
  const added = Object.keys(table).filter(k => !has(was, k));
  const removed = Object.keys(was).filter(k => !has(table, k));
  const changed = Object.keys(table).filter(k => has(was, k) && JSON.stringify(table[k]) !== JSON.stringify(was[k]));
  return { added, changed, removed };
}
