/* The edits of the Sources tab that can be refused or that take something with them (owner request 2026-11-27, points
   9 and 10 of the review of that day). They change the entries in place, as the tab does, and say why they did not. */

export interface Cur {
  sources: Record<string, any>;
  lists: Record<string, any>;
  axis_lists: Record<string, string>;
}
export type Refusal = 'exists' | 'no_list' | 'taken';

export function addSource(cur: Cur, name: string): Refusal | null {
  if (name in cur.sources) return 'exists';
  cur.sources[name] = { kind: 'url' };
  return null;
}

export function addList(cur: Cur, name: string): Refusal | null {
  if (name in cur.lists) return 'exists';
  cur.lists[name] = { kind: 'class', root: '' };
  return null;
}

/* the dimensions that answer from the list *name* */
export const dimensionsOfList = (cur: Cur, name: string): string[] =>
  Object.entries(cur.axis_lists).filter(([, list]) => list === name).map(([dimension]) => dimension);

/* removes the list and every dimension that answered from it; those dimensions */
export function removeList(cur: Cur, name: string): string[] {
  const gone = dimensionsOfList(cur, name);
  delete cur.lists[name];
  for (const dimension of gone) delete cur.axis_lists[dimension];
  return gone;
}

/* a dimension answers from the first list until another is chosen */
export function addDimension(cur: Cur, dimension: string): Refusal | null {
  const first = Object.keys(cur.lists)[0];
  if (first === undefined) return 'no_list';
  if (dimension in cur.axis_lists) return 'taken';
  cur.axis_lists[dimension] = first;
  return null;
}

/* the dimensions of the spec that answer from no list yet, in the spec's order */
export const dimensionChoices = (cur: Cur, spec: string[]): string[] => spec.filter(dimension => !(dimension in cur.axis_lists));

/* what a Save of the tab writes: the sources file when it has edits, and each data file that has: null where there is nothing */
export function savePlan(sourcesDirty: boolean, dataDirty: string[]): { sources: boolean; files: string[] } | null {
  if (!sourcesDirty && !dataDirty.length) return null;
  return { sources: sourcesDirty, files: [...dataDirty] };
}
