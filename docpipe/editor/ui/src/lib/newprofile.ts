/* What the dialog "New profile" can tell before the server is asked (owner request 2026-11-27, point 14): the name against
   the pattern of the server (docpipe/newprofile.py NAME) and the profiles that exist, the copy against the profiles, the draft
   from the shapes against its address, an address against http(s). One reason at a time, the first that holds, or null.
   Plain functions without the page's libraries, so that a test can run them with node. */
export const NAME = /^[a-z][a-z0-9_]*$/;
export type Reason = 'name_empty' | 'name_pattern' | 'name_taken' | 'copy_unknown' | 'address_form' | 'shapes_address';

export interface Form {
  name: string; names: string[]; start: 'empty' | 'copy'; from: string | null;
  draft: 'none' | 'shapes' | 'bundled'; addresses: { ontology: string; shapes: string; graph: string };
}

export function reasonOf(f: Form): Reason | null {
  const name = f.name.trim();
  if (!name) return 'name_empty';
  if (!NAME.test(name)) return 'name_pattern';
  if (f.names.includes(name)) return 'name_taken';
  if (f.start === 'copy' && (!f.from || !f.names.includes(f.from))) return 'copy_unknown';
  for (const v of Object.values(f.addresses)) {
    const a = v.trim();
    if (a && !/^https?:\/\//.test(a)) return 'address_form';
  }
  if (f.start === 'empty' && f.draft === 'shapes' && !f.addresses.shapes.trim()) return 'shapes_address';
  return null;
}
