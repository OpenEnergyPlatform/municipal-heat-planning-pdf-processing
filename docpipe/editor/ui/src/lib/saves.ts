/* What a successful save is, what it means for a harvest and when a tab shows older data than the server has (owner request
   2026-11-27, points 8 and 11). Plain functions without the page's libraries, so that a test can run them with node. The
   words of the page stand in lib/nav.ts. */

/* what the server says a save does to a harvest that exists (docpipe/editor/changes.py): the documents read from now on, how
   many harvested documents keep their reading, the stages whose next rebuild takes it */
export interface Effect { harvest: boolean; documents: number | null; stages: number[] }

const isObj = (x: unknown): x is Record<string, any> => !!x && typeof x === 'object' && !Array.isArray(x);

/* the answers of these endpoints are no "saved" but a write all the same: the lists of a fetch put into the profile */
const WRITES_WITHOUT_SAVED = ['/api/sources/apply'];

/* Whether a request that came back is a save that wrote: a POST to ".../save" or ".../revert" whose answer says saved, or an
   apply of a fetch without an error. A refused or moved save is none. */
export function isSave(method: string, url: string, answer: unknown): boolean {
  if (method !== 'POST' || !isObj(answer)) return false;
  const path = url.split('?')[0];
  if (WRITES_WITHOUT_SAVED.includes(path)) return typeof answer.error !== 'string';
  return (path.endsWith('/save') || path.endsWith('/revert')) && answer.saved === true;
}

/* the effect an answer carries, or null where it carries none or a malformed one */
export function effectOf(answer: unknown): Effect | null {
  if (!isObj(answer) || !isObj(answer.effect)) return null;
  const e = answer.effect;
  if (typeof e.harvest !== 'boolean' || !Array.isArray(e.stages)) return null;
  return { harvest: e.harvest, documents: typeof e.documents === 'number' ? e.documents : null, stages: e.stages.filter((n: unknown) => typeof n === 'number') };
}

/* What a tab does when a save happened somewhere: nothing where it is up to date, it loads its data again where it holds no
   unsaved edit, it shows the bar "saved elsewhere" where it does (never silently older data, never lost edits). */
export type Sync = 'none' | 'reload' | 'bar';
export function syncOf(revision: number, seen: number, unsavedEdits: boolean): Sync {
  if (revision === seen) return 'none';
  return unsavedEdits ? 'bar' : 'reload';
}
