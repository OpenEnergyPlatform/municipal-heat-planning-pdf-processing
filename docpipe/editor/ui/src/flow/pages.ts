/* The pages field of the dry run: a page ("12"), a range ("3-9") or a list of them ("3-5, 8"), read the way the server
   reads it (docpipe/editor/flowtry.py pages_of). An input that is none of these is an error, never every page. No import
   that runs and no words of the page, so node can run it in a test. */
export type Pages = { ranges: [number, number][] | null } | { error: true };

const ONE = /^([0-9]+)(?:\s*[-\u2013\u2014]\s*([0-9]+))?$/;

export function parsePages(text: string): Pages {
  if (!text.trim()) return { ranges: null };
  const ranges: [number, number][] = [];
  for (const part of text.split(/[,;]/)) {
    const m = ONE.exec(part.trim());
    if (!m) return { error: true };
    const first = Number(m[1]);
    const last = m[2] === undefined ? first : Number(m[2]);
    if (first < 1 || last < first) return { error: true };
    ranges.push([first, last]);
  }
  return { ranges };
}
