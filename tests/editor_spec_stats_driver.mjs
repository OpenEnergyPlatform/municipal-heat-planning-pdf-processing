// Driver of tests/test_editor_spec_stats.py: what the Spec tab shows of a run's statistics (spec/stats.ts), the refusal and
// the hint of a word typed into a dictionary (spec/model.ts), and the folds of the side columns (spec/folds.ts), with the
// page's own modules, their types stripped by node. Reads a JSON list of jobs from stdin, writes the answers as a JSON
// list. `broken` names a deliberate defect the test uses to show that its checks can fail.
import { readFileSync } from 'node:fs';
import { registerHooks } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

registerHooks({
  resolve(specifier, context, next) {
    if (/^\.\.?\//.test(specifier) && !/\.[cm]?[jt]sx?$/.test(specifier)) {
      try { return next(specifier + '.ts', context); } catch { /* not a TypeScript file */ }
    }
    return next(specifier, context);
  },
});

const here = dirname(fileURLToPath(import.meta.url));
const SRC = join(here, '..', 'docpipe', 'editor', 'ui', 'src', 'spec');
const S = await import(pathToFileURL(join(SRC, 'stats.ts')).href);
const M = await import(pathToFileURL(join(SRC, 'model.ts')).href);
const F = await import(pathToFileURL(join(SRC, 'folds.ts')).href);

const clone = v => JSON.parse(JSON.stringify(v));

function states(job) {
  if (job.broken === 'ignore_field') return S.statesOf(job.stats, null, job.axis);   // every field's added up
  return S.statesOf(job.stats, job.uri, job.axis);
}

function wordings(job) {
  let rows = S.wordingRows(job.stats, job.axis, job.list);
  if (job.broken === 'never_held') rows = rows.map(r => ({ ...r, held: false }));
  if (job.broken === 'no_entry') rows = rows.map(r => ({ ...r, entry: null }));
  return rows;
}

/* the button "take as a spelling": the list after it */
function take(job) {
  const list = clone(job.list);
  const row = S.wordingRows(job.stats, job.axis, list)[job.row];
  let target = row.entry;
  if (job.broken === 'first_entry') target = Object.keys(list)[0];   // the wrong entry
  const done = row.entry === null || row.held ? false : M.addWord(list, target, row.wording);
  return { done, list };
}

function refusal(job) {
  const list = clone(job.list);
  let why = M.wordRefusal(list, job.id, job.word);
  if (job.broken === 'silent') why = null;                            // says nothing
  const at = M.wordStandsAt(list, job.id, job.word).map(e => e.id);
  const taken = M.addWord(list, job.id, job.word);
  return { why, at, taken, list };
}

/* "move it here": the word leaves the entry that holds it and lands on this one */
function move(job) {
  if (job.broken === 'copy') {                                         // put here, and left where it was
    const copy = clone(job.list);
    M.addWord(copy, job.to, job.word);
    return { done: true, list: copy };
  }
  const list = clone(job.list);
  const done = M.moveWord(list, job.from, job.word, job.to);
  return { done, list };
}

function folds(job) {
  const store = job.storage === 'throws'
    ? () => { throw new Error('blocked'); }
    : (() => { const data = { ...(job.initial || {}) }; return () => ({
      getItem: k => (k in data ? data[k] : null),
      setItem: (k, v) => { data[k] = v; },
      dump: () => data,
    }); })();
  const handle = store;
  const out = {};
  if (job.write) {
    F.writeFolds(handle, job.write);
  }
  out.read = job.broken === 'ignore_stored' ? { nav: false, panel: false } : F.readFolds(handle);
  if (job.storage !== 'throws') out.stored = handle().dump !== undefined ? handle().dump() : null;
  return out;
}

const KINDS = { states, wordings, take, refusal, move, folds };
const jobs = JSON.parse(readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(jobs.map(j => KINDS[j.kind](j))));
