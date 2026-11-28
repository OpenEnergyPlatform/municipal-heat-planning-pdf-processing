// Driver of tests/test_editor_flow_page.py: reads the pages field of the dry run, what the section Run of the Flow tab
// has edited, how many steps a step holds and the prompt a step asks with, with the page's own modules
// (docpipe/editor/ui/src/flow/pages.ts, runedits.ts, removal.ts and model.ts, as they stand, their types stripped by
// node) for the jobs it reads from stdin (a JSON list) and writes the answers as a JSON list. `broken` names a
// deliberate defect the test uses to show that its checks can fail.
import { readFileSync } from 'node:fs';
import { registerHooks } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

// the words of the page (lib/i18n.tsx draws with React, which node does not read): the English text as it is
const I18N = 'export const t = (s, v) => s.replace(/\\{(\\w+)\\}/g, (m, k) => (v && k in v ? String(v[k]) : m));'
  + 'export const tn = (n, one, many, v) => t(n === 1 ? one : many, { n, ...(v || {}) });'
  + 'export const tr = s => s || ""; export const num = n => String(n); export const rich = s => s;';

// the page's sources import each other without an extension, as the bundler takes them
registerHooks({
  resolve(specifier, context, next) {
    if (/^\.\.?\/(.*\/)?i18n$/.test(specifier)) {
      return { url: 'data:text/javascript,' + encodeURIComponent(I18N), shortCircuit: true };
    }
    if (/^\.\.?\//.test(specifier) && !/\.[cm]?[jt]sx?$/.test(specifier)) {
      try { return next(specifier + '.ts', context); } catch { /* not a TypeScript file */ }
    }
    return next(specifier, context);
  },
});

const here = dirname(fileURLToPath(import.meta.url));
const SRC = join(here, '..', 'docpipe', 'editor', 'ui', 'src', 'flow');
const P = await import(pathToFileURL(join(SRC, 'pages.ts')).href);
const E = await import(pathToFileURL(join(SRC, 'runedits.ts')).href);
const R = await import(pathToFileURL(join(SRC, 'removal.ts')).href);
const M = await import(pathToFileURL(join(SRC, 'model.ts')).href);

/* the pages field as the page reads it: [first, last] pairs, null for every page, 'error' where it is not understood */
function pages(job) {
  if (job.broken === 'whole') {       // an input that is not a range runs the whole document, as the page once did
    const m = /^\s*(\d+)\s*-\s*(\d+)\s*$/.exec(job.text);
    return m ? [[Number(m[1]), Number(m[2])]] : null;
  }
  const got = P.parsePages(job.text);
  return 'error' in got ? 'error' : got.ranges;
}

/* the names of the rules and machine values edited away from the loaded ones */
function edits(job) {
  if (job.broken === 'shallow') {     // looks at numbers only: an edit of a list or a map is never seen
    return job.rules.filter(r => typeof r.value === 'number' && Object.prototype.hasOwnProperty.call(job.cur, r.name) && job.cur[r.name] !== r.value).map(r => r.name);
  }
  return [...Object.keys(E.changedRules(job.rules, job.cur)), ...Object.keys(E.changedMachine(job.machine || [], job.mcur || {}))];
}

function holds(job) {
  if (job.broken === 'top') return Array.isArray(job.step.steps) ? job.step.steps.length : 0;   // only the first level
  return R.holdsSteps(job.step);
}

/* the prompt each step of job.steps asks with, by its id, null where it asks none */
function prompts(job) {
  const d = { prompts: job.prompts, prompt_ids: job.ids };
  return job.steps.map(n => {
    if (job.broken === 'kind') {      // the prompt of the box's kind of request, as the canvas once said it
      const b = M.stepBox(job.lib, n);
      return b && b.asks && job.prompts[b.asks] ? job.prompts[b.asks].id : null;
    }
    const found = M.promptOf(job.lib, d, n);
    return found ? found.id : null;
  });
}

const jobs = JSON.parse(readFileSync(0, 'utf8'));
const answers = jobs.map(job => {
  if (job.op === 'pages') return pages(job);
  if (job.op === 'edits') return edits(job);
  if (job.op === 'holds') return holds(job);
  if (job.op === 'prompts') return prompts(job);
  throw new Error('no op ' + job.op);
});
process.stdout.write(JSON.stringify(answers));
