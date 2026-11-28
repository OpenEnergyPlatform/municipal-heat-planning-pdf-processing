/* What the page remembers per profile in the browser (owner request 2026-11-27, point 14): the corpus database of the Graph
   tab's test write. Reading and writing never throw; where the storage is blocked or empty the page works without it. */
export interface KeptStorage { getItem(key: string): string | null; setItem(key: string, value: string): void }

export const dbKey = (profile: string) => 'docpipe-edit-graph-db:' + profile;

export function keptRead(storage: KeptStorage | null | undefined, key: string): string {
  try { return (storage && storage.getItem(key)) || ''; } catch { return ''; }
}
export function keptWrite(storage: KeptStorage | null | undefined, key: string, value: string): void {
  try { if (storage) storage.setItem(key, value); } catch { /* the page works without it */ }
}
