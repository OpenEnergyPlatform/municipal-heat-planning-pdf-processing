// Driver of tests/test_editor_shell.py: runs the page's own plain modules (docpipe/editor/ui/src/lib/saves.ts, newprofile.ts
// and kept.ts, as they stand, their types stripped by node) for the jobs it reads from stdin (a JSON list) and writes the
// answers as a JSON list. `broken` names a deliberate defect the test uses to show that its checks can fail.
import { readFileSync } from 'node:fs';
import { registerHooks } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

// the page's sources import each other without an extension, as the bundler takes them
registerHooks({
  resolve(specifier, context, next) {
    if (/^\.\.?\//.test(specifier) && !/\.[cm]?[jt]sx?$/.test(specifier)) {
      try { return next(specifier + '.ts', context); } catch { /* not a TypeScript file */ }
    }
    return next(specifier, context);
  },
});

const here = dirname(fileURLToPath(import.meta.url));
const LIB = join(here, '..', 'docpipe', 'editor', 'ui', 'src', 'lib');
const S = await import(pathToFileURL(join(LIB, 'saves.ts')).href);
const N = await import(pathToFileURL(join(LIB, 'newprofile.ts')).href);
const K = await import(pathToFileURL(join(LIB, 'kept.ts')).href);

function isSave(job) {
  if (job.broken === 'any_saved') return !!(job.answer && job.answer.saved !== undefined);   // a refused save counts too
  if (job.broken === 'get') return S.isSave('POST', job.url, job.answer) || S.isSave('GET', job.url, job.answer);
  return S.isSave(job.method || 'POST', job.url, job.answer);
}

function syncOf(job) {
  if (job.broken === 'ignore_edits') return S.syncOf(job.revision, job.seen, false);          // edits overwritten by a reload
  if (job.broken === 'never') return 'none';
  return S.syncOf(job.revision, job.seen, job.edits);
}

function reasonOf(job) {
  const f = job.form;
  if (job.broken === 'only_empty') return f.name.trim() ? null : 'name_empty';                // as the old button: any name
  return N.reasonOf(f);
}

/* a storage that works, one that throws, and none */
function kept(job) {
  const data = { ...(job.stored || {}) };
  const good = { getItem: k => (k in data ? data[k] : null), setItem: (k, v) => { data[k] = v; } };
  const bad = { getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); } };
  const storage = job.storage === 'throws' ? bad : job.storage === 'none' ? null : good;
  const out = {};
  try {
    if (job.write != null) K.keptWrite(storage, K.dbKey(job.profile), job.write);
    out.read = K.keptRead(storage, K.dbKey(job.profile));
    out.other = K.keptRead(storage, K.dbKey(job.other || 'other'));
    out.threw = false;
  } catch (e) { out.threw = true; }
  out.stored = data;
  return out;
}

const jobs = JSON.parse(readFileSync(0, 'utf8'));
const answers = jobs.map(job => {
  if (job.op === 'isSave') return isSave(job);
  if (job.op === 'effectOf') return S.effectOf(job.answer);
  if (job.op === 'syncOf') return syncOf(job);
  if (job.op === 'reasonOf') return reasonOf(job);
  if (job.op === 'kept') return kept(job);
  throw new Error('no op ' + job.op);
});
process.stdout.write(JSON.stringify(answers));
