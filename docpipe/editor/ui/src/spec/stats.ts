/* What the Spec tab shows of a run's statistics (GET /api/stats, the newest stats/*.json of the harvest folder): the
   states of the coordinates of a field or a dimension, the wordings the model mapped onto an entry of a list although no
   spelling of the list matched, and the answers outside a list. Pure functions of the statistics and the spec's list, so
   tests/test_editor_spec_stats.py runs this file as it stands (owner request 2026-11-27, point 6). No import that runs. */

type Obj = Record<string, any>;
const isObj = (v: unknown): v is Obj => v !== null && typeof v === 'object' && !Array.isArray(v);
const termOf = (id: string): string => { const m = /[/#]([^/#]+)$/.exec(id); return m ? m[1] : id; };

export interface Foreign { value: string; wording: string; coordinates: number }
export interface Outside { given: string; wording: string; answers: number }
export interface StatsParts {
  documents: number; tuples: number;
  states: Record<string, Record<string, Record<string, number>>>;
  foreign: Record<string, Foreign[]>;
  outside: Record<string, Outside[]>;
}
export interface StatsReply { harvest: boolean; file: string | null; written: string | null; why: string | null; stats: StatsParts | null }

/* the order the states are shown in: what was read first, then what is still open, then what was never asked */
export const STATE_ORDER = ['read', 'derived', 'unstated', 'unbacked', 'exhausted', 'unanswered', 'out_of_slice'];
const rank = (s: string) => { const i = STATE_ORDER.indexOf(s); return i < 0 ? STATE_ORDER.length : i; };

/* the states of the coordinates of one dimension, [state, coordinates] in the order above; of one field's, where *uri*
   is given, else of every field's added up */
export function statesOf(stats: StatsParts | null, uri: string | null, axis: string): [string, number][] {
  if (!stats) return [];
  const sum: Record<string, number> = {};
  for (const [field, axes] of Object.entries(stats.states || {})) {
    if (uri !== null && field !== uri) continue;
    const one = isObj(axes) ? axes[axis] : undefined;
    if (!isObj(one)) continue;
    for (const [state, n] of Object.entries(one)) sum[state] = (sum[state] || 0) + (typeof n === 'number' ? n : 0);
  }
  return Object.entries(sum).sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0]));
}

/* the dimensions a field has coordinates of, each with its states */
export function axesOfField(stats: StatsParts | null, uri: string): [string, [string, number][]][] {
  if (!stats || !isObj(stats.states) || !isObj(stats.states[uri])) return [];
  return Object.keys(stats.states[uri]).map(axis => [axis, statesOf(stats, uri, axis)] as [string, [string, number][]])
    .filter(x => x[1].length > 0);
}

/* the entry of *list* that a value of the statistics names: the key as it stands, else the one whose last part of an
   IRI is the same */
export function entryKey(list: unknown, value: string): string | null {
  if (!isObj(list)) return null;
  if (Object.prototype.hasOwnProperty.call(list, value)) return value;
  const t = termOf(value);
  return Object.keys(list).find(k => termOf(k) === t) ?? null;
}

export interface WordingRow {
  value: string; wording: string; coordinates: number;
  /* the key of the entry in the list the wording was mapped to, null where this list has no such entry */
  entry: string | null; label: string;
  /* the wording already stands at that entry, as its name or one of its spellings */
  held: boolean;
}

/* the wordings read off *list* for *axis*, most often first (the statistics give them so); a wording that already is a
   word of its entry is marked, one whose entry the list does not have has no entry */
export function wordingRows(stats: StatsParts | null, axis: string, list: unknown): WordingRow[] {
  if (!stats || !isObj(stats.foreign) || !Array.isArray(stats.foreign[axis])) return [];
  return stats.foreign[axis].map(r => {
    const entry = entryKey(list, r.value);
    const raw = entry === null ? undefined : (list as Obj)[entry];
    const label = Array.isArray(raw) ? String(raw[0] ?? '') : isObj(raw) && raw.label != null ? String(raw.label) : '';
    const words = Array.isArray(raw) ? raw.slice(1).map(String) : isObj(raw) && Array.isArray(raw.spellings) ? raw.spellings.map(String) : [];
    return {
      value: r.value, wording: r.wording, coordinates: r.coordinates, entry, label,
      held: entry !== null && (label === r.wording.trim() || words.includes(r.wording.trim())),
    };
  });
}

/* the answers outside the list of *axis*, as the statistics have them */
export function outsideRows(stats: StatsParts | null, axis: string): Outside[] {
  return stats && isObj(stats.outside) && Array.isArray(stats.outside[axis]) ? stats.outside[axis] : [];
}
