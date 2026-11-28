/* Which of the Spec tab's two side columns (the list on the left, the settings on the right) are folded, kept in the
   browser per tab (owner request 2026-11-27, UX-13). The page works without storage: a read that fails gives both
   columns open, a write that fails is dropped. No import that runs, so tests/test_editor_spec_stats.py runs this file as
   it stands. */

export interface Folds { nav: boolean; panel: boolean }
export interface StorageLike { getItem(key: string): string | null; setItem(key: string, value: string): void }
export const FOLDS_KEY = 'docpipe-edit-spec-folds';

export function readFolds(storage: () => StorageLike): Folds {
  const open = { nav: false, panel: false };
  try {
    const raw = storage().getItem(FOLDS_KEY);
    const v = raw ? JSON.parse(raw) : null;
    if (v === null || typeof v !== 'object' || Array.isArray(v)) return open;
    return { nav: v.nav === true, panel: v.panel === true };
  } catch { return open; }
}

export function writeFolds(storage: () => StorageLike, folds: Folds): void {
  try { storage().setItem(FOLDS_KEY, JSON.stringify({ nav: folds.nav, panel: folds.panel })); } catch { /* the page works without it */ }
}
